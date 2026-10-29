// Guarda la ruta del proyecto para que el .exe empaquetado sepa dónde están .venv, .env y la BD.
const fs = require("fs");
const path = require("path");
fs.writeFileSync(path.join(__dirname, "root.txt"), path.resolve(__dirname, ".."), "utf8");
console.log("root.txt →", path.resolve(__dirname, ".."));
