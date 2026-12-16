// Descarga uv.exe (desde PyPI) a desktop/bin/ para empaquetarlo en el instalador:  node get-uv.js
// uv es la herramienta que, en la PC del usuario, descarga Python 3.12 y las librerías de SchedFlow.
const { execFileSync } = require("child_process");
const fs = require("fs"), os = require("os"), path = require("path");
const tmp = fs.mkdtempSync(path.join(os.tmpdir(), "uv-"));
execFileSync("python", ["-m", "pip", "download", "uv", "--only-binary=:all:", "--platform", "win_amd64", "--no-deps", "-d", tmp], { stdio: "inherit" });
const whl = fs.readdirSync(tmp).find((f) => f.endsWith(".whl"));
execFileSync("python", ["-c", `import zipfile,sys;z=zipfile.ZipFile(sys.argv[1]);n=[x for x in z.namelist() if x.endswith('/uv.exe')][0];open(sys.argv[2],'wb').write(z.read(n))`,
  path.join(tmp, whl), path.join(__dirname, "bin", "uv.exe")], { stdio: "inherit" });
console.log("bin/uv.exe listo ←", whl);
