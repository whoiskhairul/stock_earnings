const JSON_HEADERS = { "Content-Type": "application/json" };

async function request(path, options = {}) {
  const response = await fetch(path, {
    headers: JSON_HEADERS,
    ...options
  });
  const data = await response.json().catch(() => ({}));
  if (!response.ok) {
    const detail = data.detail || data.non_field_errors || JSON.stringify(data);
    throw new Error(detail || `Request failed: ${response.status}`);
  }
  return data;
}

export function listCompanies() {
  return request("/api/companies/");
}

export function createCompany(payload) {
  return request("/api/companies/", {
    method: "POST",
    body: JSON.stringify(payload)
  });
}

export function listWatches() {
  return request("/api/earnings-watches/");
}

export function createWatch(payload) {
  return request("/api/earnings-watches/", {
    method: "POST",
    body: JSON.stringify(payload)
  });
}

export function cancelWatch(id) {
  return request(`/api/earnings-watches/${id}/cancel/`, {
    method: "POST",
    body: JSON.stringify({})
  });
}

export function getWatchResults(id) {
  return request(`/api/earnings-watches/${id}/results/`);
}

export function testTelegram() {
  return request("/api/settings/test-telegram", {
    method: "POST",
    body: JSON.stringify({})
  });
}
