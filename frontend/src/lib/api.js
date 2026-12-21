import axios from "axios";

const http = axios.create({ baseURL: `${process.env.REACT_APP_BACKEND_URL}/api`, timeout: 60000 });

export const errMsg = (e) => e?.response?.data?.detail || "Não foi possível completar a consulta.";

export const api = {
  networks: () => http.get("/networks").then((r) => r.data),
  portfolio: () => http.get("/portfolio").then((r) => r.data),
  createWallet: (body) => http.post("/wallets", body).then((r) => r.data),
  updateWallet: (id, body) => http.patch(`/wallets/${id}`, body).then((r) => r.data),
  deleteWallet: (id) => http.delete(`/wallets/${id}`),
  clearWallets: () => http.delete("/wallets").then((r) => r.data),
  wallets: (params) => http.get("/wallets", { params }).then((r) => r.data),
  wallet: (id) => http.get(`/wallets/${id}`).then((r) => r.data),
  assets: (id, refresh = false) => http.get(`/wallets/${id}/assets`, { params: { refresh } }).then((r) => r.data),
  transfers: (id, params) => http.get(`/wallets/${id}/transfers`, { params }).then((r) => r.data),
  bulkImport: (addresses) => http.post("/wallets/bulk-import", { addresses }).then((r) => r.data),
  rescan: () => http.post("/wallets/rescan").then((r) => r.data),
  importJob: (id) => http.get(`/import-jobs/${id}`).then((r) => r.data),
};
