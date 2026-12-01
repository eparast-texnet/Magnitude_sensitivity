// Probabilistic array-design page: entry module.
//
// The map library's stylesheet is imported (by map-view) before the page
// stylesheet, the same order the original page loaded them in.

import "./map-view";
import "../styles/array-design.css";
import { checkHealth } from "../shared/api";
import { setStatus } from "./dom";
import { initFigure } from "./figure";
import { initProject } from "./project";
import { applyAoiVisibility, applyAreaVisibility, applyFocusFields, refreshLists } from "./render";
import { initResults } from "./results";
import { initTools } from "./tools";

initTools();
initResults();
checkHealth().catch(() => {
  setStatus("The design program is not answering. Start the tool with python -m magnitude_sensitivity and leave it running, then reload this page.", true);
});
initProject();
initFigure();
applyFocusFields();
applyAoiVisibility();
applyAreaVisibility();
refreshLists();
