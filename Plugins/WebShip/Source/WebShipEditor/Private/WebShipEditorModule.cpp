// No startup logic: the module only carries UWebShipLightmapLibrary, UWebShipEditorStyle and UWebShipUiTestLibrary
// (reflected, reached from Python as unreal.WebShipLightmapLibrary / unreal.WebShipEditorStyle / unreal.WebShipUiTestLibrary).
#include "Modules/ModuleManager.h"

IMPLEMENT_MODULE(FDefaultModuleImpl, WebShipEditor)
