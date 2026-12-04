// SPDX-License-Identifier: AGPL-3.0-or-later
#include "APIEnvir.h"
#include "ACAPinc.h"
#include "ObjectState.hpp"
#include "DG.h"
#include <shellapi.h>
#include <chrono>
#include <cmath>
#include <fstream>
#include <string>
#include <stdexcept>

namespace {
unsigned long epoch = 0;
const auto started = std::chrono::system_clock::now().time_since_epoch().count();
GS::UniString Session() {
    return GS::UniString((std::to_string(GetCurrentProcessId()) + ":" + std::to_string(started) + ":" + std::to_string(epoch)).c_str());
}
GS::UniString Stamp(const API_ProjectInfo& p) { return GS::UniString(std::to_string(p.modiStamp).c_str()); }
GS::ObjectState Error(const char* message, GSErrCode code = APIERR_GENERAL) {
    return GS::ObjectState("error", GS::ObjectState("message", message, "code", code));
}
std::wstring AppPath(const wchar_t* file) {
    wchar_t value[32768] {};
    const DWORD n = GetEnvironmentVariableW(L"APPDATA", value, 32768);
    if (!n || n >= 32768) throw std::runtime_error("APPDATA unavailable");
    return std::wstring(value) + L"\\ArchiGAD\\" + file;
}
void Authorize(const GS::ObjectState& args) {
    GS::UniString supplied;
    args.Get("token", supplied);
    std::ifstream file(AppPath(L"bridge-token.txt"));
    std::string expected;
    std::getline(file, expected);
    if (expected.size() < 32 || supplied != GS::UniString(expected.c_str())) throw std::runtime_error("Bridge authentication failed. Start the ArchiGAD assistant for this Windows user.");
}
double Number(const GS::ObjectState& obj, const char* key, double fallback = 0) {
    double value = fallback;
    if (obj.Contains(key) && !obj.Get(key, value)) throw std::runtime_error("Expected a numeric coordinate or dimension.");
    if (!std::isfinite(value) || std::abs(value) > 1000000) throw std::runtime_error("Coordinate/dimension is out of range.");
    return value;
}
API_Coord Point(const GS::ObjectState& args, const char* key) {
    GS::Array<double> xy;
    if (!args.Get(key, xy) || xy.GetSize() != 2 || !std::isfinite(xy[0]) || !std::isfinite(xy[1]) || std::abs(xy[0]) > 1000000 || std::abs(xy[1]) > 1000000)
        throw std::runtime_error("Expected [x,y] in metres.");
    return {xy[0], xy[1]};
}
const char* TypeName(API_ElemTypeID type) {
    switch(type) {
        case API_WallID: return "Wall"; case API_SlabID: return "Slab";
        case API_LineID: return "Line"; case API_ColumnID: return "Column";
        case API_BeamID: return "Beam"; case API_WindowID: return "Window";
        case API_DoorID: return "Door"; case API_ObjectID: return "Object";
        case API_ZoneID: return "Zone"; case API_RoofID: return "Roof";
        default: return "Other";
    }
}
GS::ObjectState Info() {
    API_ProjectInfo project;
    GSErrCode err = ACAPI_ProjectOperation_Project(&project);
    if (err != NoError) return Error("No project is available.", err);
    GS::Array<API_Guid> ids;
    err = ACAPI_Element_GetElemList(API_ZombieElemID, &ids);
    if (err != NoError) return Error("Cannot read the active project.", err);
    return GS::ObjectState("version", ADDON_VERSION, "session", Session(), "revision", Stamp(project),
        "title", project.projectName ? *project.projectName : GS::UniString("Untitled"),
        "path", project.projectPath ? *project.projectPath : GS::UniString(""),
        "untitled", project.untitled, "elements", ids.GetSize(), "units", "metres and radians",
        "pid", static_cast<Int32>(GetCurrentProcessId()));
}
GS::ObjectState Elements(const GS::ObjectState& args) {
    GS::Array<API_Guid> ids;
    GSErrCode err = ACAPI_Element_GetElemList(API_ZombieElemID, &ids);
    if (err != NoError) return Error("Cannot read elements.", err);
    Int32 offset = 0, limit = 100;
    args.Get("offset", offset); args.Get("limit", limit);
    if (offset < 0 || limit < 1 || limit > 200) return Error("Use offset >= 0 and limit 1..200.");
    GS::Array<GS::ObjectState> rows;
    const USize end = GS::Min(ids.GetSize(), static_cast<USize>(offset) + static_cast<USize>(limit));
    for (UIndex i = static_cast<UIndex>(offset); i < end; ++i) {
        API_Element element {};
        element.header.guid = ids[i];
        if (ACAPI_Element_Get(&element) != NoError) continue;
        GS::ObjectState row("guid", APIGuidToString(ids[i]), "type", TypeName(element.header.type.typeID),
            "story", element.header.floorInd, "layer", element.header.layer.ToInt32_Deprecated(),
            "revision", GS::UniString(std::to_string(element.header.modiStamp).c_str()));
        if (element.header.type.typeID == API_WallID) {
            row.Add("start", GS::Array<double>{element.wall.begC.x, element.wall.begC.y});
            row.Add("end", GS::Array<double>{element.wall.endC.x, element.wall.endC.y});
            row.Add("height", element.wall.height); row.Add("thickness", element.wall.thickness);
        } else if (element.header.type.typeID == API_LineID) {
            row.Add("start", GS::Array<double>{element.line.begC.x, element.line.begC.y});
            row.Add("end", GS::Array<double>{element.line.endC.x, element.line.endC.y});
        }
        rows.Push(row);
    }
    return GS::ObjectState("elements", rows, "total", ids.GetSize(), "offset", offset);
}
struct Memo {
    API_ElementMemo value {};
    ~Memo() { ACAPI_DisposeElemMemoHdls(&value); }
};
GSErrCode Create(const GS::ObjectState& item, API_Guid& id) {
    GS::UniString kind;
    item.Get("type", kind);
    API_Element e {};
    Memo memo;
    if (kind == "wall") e.header.type = API_WallID;
    else if (kind == "line") e.header.type = API_LineID;
    else if (kind == "slab") e.header.type = API_SlabID;
    else throw std::runtime_error("Supported create types: wall, line, rectangular slab.");
    GSErrCode err = ACAPI_Element_GetDefaults(&e, nullptr);
    if (err != NoError) return err;
    if (item.Contains("story")) {
        Int32 story = 0;
        if (!item.Get("story", story) || story < -1000 || story > 1000) throw std::runtime_error("Invalid story index.");
        e.header.floorInd = static_cast<short>(story);
    }
    if (kind == "wall" || kind == "line") {
        API_Coord start = Point(item, "start"), end = Point(item, "end");
        if (std::hypot(end.x-start.x, end.y-start.y) < 0.0001) throw std::runtime_error("Zero-length element.");
        if (kind == "line") { e.line.begC = start; e.line.endC = end; }
        else {
            e.wall.begC = start; e.wall.endC = end; e.wall.angle = 0;
            e.wall.modelElemStructureType = API_BasicStructure;
            e.wall.thickness = Number(item, "thickness", 0.2);
            e.wall.relativeTopStory = 0; e.wall.height = Number(item, "height", 3);
            e.wall.bottomOffset = Number(item, "elevation", 0);
            if (e.wall.thickness <= 0 || e.wall.height <= 0) throw std::runtime_error("Wall dimensions must be positive.");
        }
    } else {
        API_Coord origin = Point(item, "origin");
        double width = Number(item, "width"), depth = Number(item, "depth");
        if (width <= 0 || depth <= 0) throw std::runtime_error("Slab width/depth must be positive.");
        e.slab.modelElemStructureType = API_BasicStructure;
        e.slab.thickness = Number(item, "thickness", 0.2); e.slab.level = Number(item, "elevation", 0);
        if (e.slab.thickness <= 0) throw std::runtime_error("Slab thickness must be positive.");
        e.slab.poly.nCoords = 5; e.slab.poly.nSubPolys = 1; e.slab.poly.nArcs = 0;
        memo.value.coords = reinterpret_cast<API_Coord**>(BMhAllClear(6 * sizeof(API_Coord)));
        memo.value.pends = reinterpret_cast<Int32**>(BMhAllClear(2 * sizeof(Int32)));
        if (!memo.value.coords || !memo.value.pends) return APIERR_MEMFULL;
        (*memo.value.coords)[1] = origin;
        (*memo.value.coords)[2] = {origin.x+width, origin.y};
        (*memo.value.coords)[3] = {origin.x+width, origin.y+depth};
        (*memo.value.coords)[4] = {origin.x, origin.y+depth};
        (*memo.value.coords)[5] = origin; (*memo.value.pends)[1] = 5;
    }
    err = ACAPI_Element_Create(&e, kind == "slab" ? &memo.value : nullptr);
    id = e.header.guid;
    return err;
}
GS::ObjectState Apply(const GS::ObjectState& args) {
    Authorize(args);
    API_ProjectInfo p;
    if (ACAPI_ProjectOperation_Project(&p) != NoError) return Error("Open a project first.");
    GS::UniString expected, revision;
    if (!args.Get("session", expected) || expected != Session() || !args.Get("revision", revision) || revision != Stamp(p))
        return Error("Project changed after the preview. Read context and review the change again.");
    GS::Array<GS::ObjectState> operations;
    if (!args.Get("operations", operations) || operations.IsEmpty() || operations.GetSize() > 100)
        return Error("Supply 1..100 operations.");
    // Check a deadline on the host thread: a timed-out queued call cannot run later.
    double expires = 0;
    const double now = std::chrono::duration<double>(std::chrono::system_clock::now().time_since_epoch()).count();
    if (!args.Get("expires_unix", expires) || !std::isfinite(expires) || expires < now || expires > now + 120)
        return Error("The queued edit expired; no elements were changed.");
    GS::Array<GS::UniString> created;
    GS::UniString detail;
    GSErrCode err = ACAPI_CallUndoableCommand("ArchiGAD edit", [&]() -> GSErrCode {
        try {
            for (const auto& operation : operations) {
                GS::UniString action; operation.Get("action", action);
                if (action == "create") {
                    API_Guid id;
                    GSErrCode result = Create(operation, id);
                    if (result != NoError) return result;
                    created.Push(APIGuidToString(id));
                } else if (action == "move" || action == "delete") {
                    GS::Array<GS::UniString> strings;
                    if (!operation.Get("guids", strings) || strings.IsEmpty() || strings.GetSize() > 100)
                        throw std::runtime_error("Supply 1..100 element GUIDs.");
                    GS::Array<API_Guid> ids;
                    GS::Array<API_Neig> neigs;
                    for (const auto& str : strings) {
                        API_Guid id = APIGuidFromString(str.ToCStr().Get());
                        API_Element existing {}; existing.header.guid = id;
                        if (id == APINULLGuid || ACAPI_Element_Get(&existing) != NoError)
                            throw std::runtime_error("An element no longer exists; read the model again.");
                        ids.Push(id); neigs.Push(API_Neig(id));
                    }
                    GSErrCode result;
                    if (action == "delete") result = ACAPI_Element_Delete(ids);
                    else {
                        API_EditPars edit {}; edit.typeID = APIEdit_Drag; edit.withDelete = true;
                        edit.endC = {Number(operation,"dx"), Number(operation,"dy"), Number(operation,"dz")};
                        result = ACAPI_Element_Edit(&neigs, edit);
                    }
                    if (result != NoError) return result;
                } else throw std::runtime_error("Supported actions: create, move, delete.");
            }
            return NoError;
        } catch (const std::exception& ex) { detail = ex.what(); return APIERR_BADPARS; }
    });
    if (err != NoError) return GS::ObjectState("error", GS::ObjectState("code", err, "message",
        detail.IsEmpty() ? GS::UniString("Archicad rejected the edit batch. Inspect the model before retrying.") : detail));
    return GS::ObjectState("created", created, "operations", operations.GetSize(), "undo", "Ctrl+Z in Archicad", "saved", false);
}
class Command final : public API_AddOnCommand {
public:
    GS::String GetName() const override { return "Execute"; }
    GS::String GetNamespace() const override { return "ArchiGAD"; }
    GS::Optional<GS::UniString> GetSchemaDefinitions() const override { return GS::NoValue; }
    GS::Optional<GS::UniString> GetInputParametersSchema() const override { return GS::NoValue; }
    GS::Optional<GS::UniString> GetResponseSchema() const override { return GS::NoValue; }
    API_AddOnCommandExecutionPolicy GetExecutionPolicy() const override { return API_AddOnCommandExecutionPolicy::ScheduleForExecutionOnMainThread; }
    bool IsProcessWindowVisible() const override { return false; }
    void OnResponseValidationFailed(const GS::ObjectState&) const override {}
    GS::ObjectState Execute(const GS::ObjectState& args, GS::ProcessControl&) const override {
        try {
            GS::UniString op; args.Get("operation", op);
            if (op == "context") return Info();
            if (op == "elements") return Elements(args);
            if (op == "apply") return Apply(args);
            return Error("Unknown ArchiGAD operation.");
        } catch (const std::exception& ex) { return Error(ex.what()); }
        catch (...) { return Error("Unexpected native bridge failure."); }
    }
};
GSErrCode ProjectEvent(API_NotifyEventID event, Int32) {
    if (event == APINotify_New || event == APINotify_NewAndReset || event == APINotify_Open || event == APINotify_Close) ++epoch;
    return NoError;
}
GSErrCode Menu(const API_MenuParams* args) {
    if (args->menuItemRef.itemIndex == 1) {
        try {
            const auto launcher = AppPath(L"ArchiGAD.lnk");
            if (reinterpret_cast<INT_PTR>(ShellExecuteW(nullptr, L"open", launcher.c_str(), nullptr, nullptr, SW_SHOWNORMAL)) <= 32)
                DGAlert(DG_ERROR, "ArchiGAD", "Run install.ps1 in the ArchiGAD source folder first.", "", "OK");
        } catch (...) { return APIERR_GENERAL; }
    } else DGAlert(DG_INFORMATION, "ArchiGAD " ADDON_VERSION, "Live model bridge. Units: metres. Edits are native undo steps.", "Open the AI assistant for chat, settings and MCP.", "OK");
    return NoError;
}
}
API_AddonType CheckEnvironment(API_EnvirParams* env) {
    RSGetIndString(&env->addOnInfo.name, 32000, 1, ACAPI_GetOwnResModule());
    RSGetIndString(&env->addOnInfo.description, 32000, 2, ACAPI_GetOwnResModule());
    return APIAddon_Preload;
}
GSErrCode RegisterInterface() { return ACAPI_MenuItem_RegisterMenu(32500, 0, MenuCode_UserDef, MenuFlag_Default); }
GSErrCode Initialize() {
    GSErrCode err = ACAPI_MenuItem_InstallMenuHandler(32500, Menu);
    if (err != NoError) return err;
    err = ACAPI_ProjectOperation_CatchProjectEvent(API_AllProjectNotificationMask, ProjectEvent);
    if (err != NoError) return err;
    return ACAPI_AddOnAddOnCommunication_InstallAddOnCommandHandler(GS::NewOwned<Command>());
}
GSErrCode FreeData() { return ACAPI_ProjectOperation_CatchProjectEvent(API_AllProjectNotificationMask, nullptr); }
