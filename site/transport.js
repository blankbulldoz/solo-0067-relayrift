export async function api(path, body) {
  const settings = body === undefined ? {} : {
    method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(body),
  };
  const response = await fetch(`/api/${path}`, settings);
  const data = await response.json();
  if (!response.ok) {
    const error = new Error(data.error || "请求未能完成");
    error.reason = data.reason;
    throw error;
  }
  return data;
}

export function query(path, params) {
  return `${path}?${new URLSearchParams(params)}`;
}
