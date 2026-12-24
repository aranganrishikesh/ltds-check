"use strict";
const $ = (id) => document.getElementById(id);
let worker, urls = [];

function say(text, isError = false) {
  $("status").textContent = text;
  $("status").classList.toggle("error", isError);
}

function link(blob) {
  const url = URL.createObjectURL(blob);
  urls.push(url);
  return url;
}

function reset() {
  urls.forEach(URL.revokeObjectURL);
  urls = [];
  $("report").removeAttribute("src");
  $("done").hidden = true;
  $("start").hidden = $("help").hidden = false;
  $("files").value = "";
  say("");
}

function finish({ html, zip, title }) {
  say("");
  $("start").inert = false;
  const page = link(new Blob([html], { type: "text/html" }));
  $("report").src = $("get-html").href = page;
  $("get-all").href = link(new Blob([zip], { type: "application/zip" }));
  $("what").textContent = title;
  $("done").hidden = false;
  $("start").hidden = $("help").hidden = true;
}

function run(files) {
  const wrong = files.filter((f) => !/\.(zip|xml)$/i.test(f.name));
  if (wrong.length) return say(`${wrong[0].name} isn't a .zip or .xml file.`, true);
  if (!worker) {
    worker = new Worker("worker.js", { type: "module" });
    worker.onmessage = ({ data }) => {
      if (data.step) say(data.step);
      else if (data.error) fail(data.error);
      else finish(data);
    };
    worker.onerror = () => fail("The checker couldn't start. It needs a recent version of Chrome, Edge, Firefox or Safari.");
  }
  $("start").inert = true;
  say("Starting. The first run downloads about 10 MB; later runs are quicker.");
  worker.postMessage({ files });
}

function fail(message) {
  say(message, true);
  $("start").inert = false;
  worker.terminate(); // start clean: a failed run can leave memory in use
  worker = undefined;
}

$("files").addEventListener("change", (e) => e.target.files.length && run([...e.target.files]));
$("demo").addEventListener("click", () => run([]));
$("again").addEventListener("click", reset);
for (const type of ["dragover", "dragleave", "drop"]) {
  document.addEventListener(type, (e) => {
    e.preventDefault(); // anywhere on the page, so a near miss doesn't open the file
    $("drop").classList.toggle("over", type === "dragover");
    if (type === "drop" && !$("start").hidden && !$("start").inert && e.dataTransfer.files.length) run([...e.dataTransfer.files]);
  });
}
