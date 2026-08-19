const API_BASE = "http://localhost:8000";

async function request(path, options) {
  const response = await fetch(`${API_BASE}${path}`, options);
  const data = await response.json();
  if (!response.ok) {
    throw new Error(data.detail || "요청이 실패했습니다.");
  }
  return data;
}

export function searchPapers(title, limit) {
  const params = new URLSearchParams({ title, limit: String(limit) });
  return request(`/api/search?${params.toString()}`);
}

export function listPapers() {
  return request("/api/papers");
}

export function savePaper(paper) {
  return request("/api/papers", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(paper),
  });
}

export function deletePaper(openalexId) {
  return request(`/api/papers/${encodeURIComponent(openalexId)}`, {
    method: "DELETE",
  });
}

export function listReports() {
  return request("/api/reports");
}

export function getReport(reportId) {
  return request(`/api/reports/${reportId}`);
}

export function saveReport(title, content) {
  return request("/api/reports", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ title, content }),
  });
}

export function deleteReport(reportId) {
  return request(`/api/reports/${reportId}`, { method: "DELETE" });
}
