import {Events} from "/wails/runtime.js";

Events.On("godotprobe:file-drop", ({data}) => launchDroppedGame(data));
