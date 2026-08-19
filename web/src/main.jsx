import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { BrowserRouter, Route, Routes } from "react-router-dom";

import ReportList from "./ReportList.jsx";
import ReportDetail from "./ReportDetail.jsx";
import "./index.css";

createRoot(document.getElementById("root")).render(
  <StrictMode>
    <BrowserRouter>
      <Routes>
        <Route path="/" element={<ReportList />} />
        <Route path="/reports/:reportId" element={<ReportDetail />} />
      </Routes>
    </BrowserRouter>
  </StrictMode>,
);
