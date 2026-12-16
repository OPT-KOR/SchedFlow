// Puente mínimo entre la pantalla de preparación y el proceso principal: sólo dos botones.
const { contextBridge, ipcRenderer } = require("electron");

contextBridge.exposeInMainWorld("jarvis", {
  retry: () => ipcRenderer.send("jarvis:retry"),
  openLog: () => ipcRenderer.send("jarvis:open-log"),
});
