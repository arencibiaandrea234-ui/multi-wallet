const KEY = "settingsToken";

export const getSettingsToken = () => {
  try {
    return sessionStorage.getItem(KEY);
  } catch {
    return null;
  }
};

export const saveSettingsToken = (token) => {
  try {
    sessionStorage.setItem(KEY, token);
  } catch {
    // sessionStorage unavailable (private mode) - user will need to log in again this tab
  }
};

export const clearSettingsToken = () => {
  try {
    sessionStorage.removeItem(KEY);
  } catch {
    // ignore
  }
};
