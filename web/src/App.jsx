import { Route, Routes } from "react-router-dom";

import ReportDetail from "./ReportDetail.jsx";
import ReportList from "./ReportList.jsx";

export default function App() {
  return (
    <Routes>
      <Route path="/" element={<ReportList />} />
      <Route path="/reports/:reportId" element={<ReportDetail />} />
      <Route path="*" element={<p className="empty">없는 주소입니다.</p>} />
    </Routes>
  );
}
