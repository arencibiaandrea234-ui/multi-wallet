import axios from "axios";

const http = axios.create({ baseURL: `${process.env.REACT_APP_BACKEND_URL}/api`, timeout: 60000 });

const TOKEN_KEY = "appToken";
// sessionStorage (not localStorage): each browser tab/window keeps its own login, so two different
// accounts open in two tabs of the same browser never share or overwrite each other's session.
export const getAppToken = () => sessionStorage.getItem(TOKEN_KEY);
export const setAppToken = (t) => sessionStorage.setItem(TOKEN_KEY, t);
export const clearAppToken = () => sessionStorage.removeItem(TOKEN_KEY);

http.interceptors.request.use((cfg) => {
  const t = getAppToken();
  if (t) cfg.headers.Authorization = `Bearer ${t}`;
  return cfg;
});
http.interceptors.response.use(
  (r) => r,
  (e) => {
    if (e?.response?.status === 401 && !e.config?.url?.startsWith("/auth/login") && !e.config?.url?.startsWith("/settings") && getAppToken()) {
      clearAppToken();
      window.dispatchEvent(new Event("app-logout"));
    }
    return Promise.reject(e);
  }
);

export const authApi = {
  login: (username, password) => http.post("/auth/login", { username, password }).then((r) => r.data),
  me: () => http.get("/auth/me").then((r) => r.data),
  logout: () => http.post("/auth/logout").then((r) => r.data),
  exportCsv: (balance = "funded") => http.get("/wallets/export.csv", { params: { balance }, responseType: "blob" }).then((r) => r.data),
};

export const errMsg = (e) => e?.response?.data?.detail || "Não foi possível completar a consulta.";

export const api = {
  networks: () => http.get("/networks").then((r) => r.data),
  portfolio: () => http.get("/portfolio").then((r) => r.data),
  createWallet: (body) => http.post("/wallets", body).then((r) => r.data),
  updateWallet: (id, body) => http.patch(`/wallets/${id}`, body).then((r) => r.data),
  deleteWallet: (id) => http.delete(`/wallets/${id}`),
  clearWallets: () => http.delete("/wallets", { timeout: 180000 }).then((r) => r.data),
  wallets: (params) => http.get("/wallets", { params }).then((r) => r.data),
  wallet: (id) => http.get(`/wallets/${id}`).then((r) => r.data),
  assets: (id, refresh = false) => http.get(`/wallets/${id}/assets`, { params: { refresh } }).then((r) => r.data),
  transfers: (id, params) => http.get(`/wallets/${id}/transfers`, { params }).then((r) => r.data),
  bulkImport: (addresses) => http.post("/wallets/bulk-import", { addresses }).then((r) => r.data),
  profileNetworks: () => http.get("/profile/networks").then((r) => r.data),
  setProfileNetworks: (enabled) => http.put("/profile/networks", { enabled }).then((r) => r.data),
  rescan: () => http.post("/wallets/rescan").then((r) => r.data),
  importJobs: (ids) => http.get("/import-jobs", { params: { ids: ids.join(",") } }).then((r) => r.data),
  importJob: (id) => http.get(`/import-jobs/${id}`).then((r) => r.data),
  pauseImportJob: (id) => http.post(`/import-jobs/${id}/pause`).then((r) => r.data),
  resumeImportJob: (id) => http.post(`/import-jobs/${id}/resume`).then((r) => r.data),
  cancelAllImportJobs: () => http.post("/import-jobs/cancel-all").then((r) => r.data),
  cancelImportJob: (id) => http.post(`/import-jobs/${id}/cancel`).then((r) => r.data),
};

const authHeader = (token) => ({ headers: { "X-Settings-Token": token } });

export const settingsApi = {
  status: () => http.get("/settings/status").then((r) => r.data),
  createPassword: (password) => http.post("/settings/password", { password }).then((r) => r.data),
  login: (password) => http.post("/settings/login", { password }).then((r) => r.data),
  logout: (token) => http.post("/settings/logout", {}, authHeader(token)).then((r) => r.data),
  changePassword: (token, current_password, new_password) =>
    http.post("/settings/change-password", { current_password, new_password }, authHeader(token)).then((r) => r.data),
  getAlchemyKey: (token) => http.get("/settings/alchemy-key", authHeader(token)).then((r) => r.data),
  setAlchemyKey: (token, api_key) => http.put("/settings/alchemy-key", { api_key }, authHeader(token)).then((r) => r.data),
  getScanConfig: (token) => http.get("/settings/scan-config", authHeader(token)).then((r) => r.data),
  setScanConfig: (token, concurrency) => http.put("/settings/scan-config", { concurrency }, authHeader(token)).then((r) => r.data),
};
