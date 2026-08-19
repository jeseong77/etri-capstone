async function readJson(response, notFoundMessage) {
  if (response.status === 404) {
    throw new Error(notFoundMessage);
  }
  if (!response.ok) {
    throw new Error(`서버가 ${response.status} 응답을 반환했습니다.`);
  }
  return response.json();
}

export async function fetchReports() {
  const response = await fetch("/api/reports");
  return readJson(response, "목록을 찾을 수 없습니다.");
}

export async function fetchReport(reportId) {
  const response = await fetch(`/api/reports/${reportId}`);
  return readJson(response, "리포트를 찾을 수 없습니다.");
}
