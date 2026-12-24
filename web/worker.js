// Runs the same Python package as the command line, inside the browser. Nothing is uploaded.
import { loadPyodide } from "./pyodide/pyodide.mjs";

const ready = (async () => {
  const py = await loadPyodide({ indexURL: new URL("./pyodide/", self.location.href).href });
  const response = await fetch("ltdscheck.zip");
  if (!response.ok) throw new Error("part of this page failed to download");
  py.unpackArchive(await response.arrayBuffer(), "zip", { extractDir: "/app" });
  py.runPython(`import sys; sys.path.insert(0, "/app")\nfrom ltdscheck.browser import check`);
  return py;
})();

self.onmessage = async ({ data: { files } }) => {
  let py, mounted = false;
  try {
    py = await ready;
    self.postMessage({ step: files.length ? "Reading and checking. A whole licence area can take a minute or two." : "Building and checking the invented network." });
    py.FS.mkdirTree("/in");
    if (files.length) {
      py.FS.mount(py.FS.filesystems.WORKERFS, { files }, "/in"); // reads from disk as needed, without a second copy in memory
      mounted = true;
    }
    const check = py.globals.get("check");
    const result = check(files.length ? "/in" : "");
    const [html, zip, title] = [result.get("html"), result.get("zip").toJs(), result.get("title")];
    result.destroy();
    self.postMessage({ html, zip, title }, [zip.buffer]);
  } catch (error) {
    const last = String(error.message || error).trim().split("\n").pop();
    const known = last.match(/LoadError: (.*)/);
    self.postMessage({ error: known ? known[1] : /memory/i.test(last) ? "This model is too large for the browser. Use the command-line version instead." : `Something went wrong: ${last}` });
  } finally {
    if (mounted) py.FS.unmount("/in");
  }
};
