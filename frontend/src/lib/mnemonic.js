import { Mnemonic, HDNodeWallet } from "ethers";

const EVM_PATH = "m/44'/60'/0'/0";

export const isValidMnemonic = (phrase) => {
  try {
    return Mnemonic.isValidMnemonic(phrase.trim().toLowerCase().split(/\s+/).join(" "));
  } catch {
    return false;
  }
};

export const deriveEvmAddresses = (phrase, count) => {
  const clean = phrase.trim().toLowerCase().split(/\s+/).join(" ");
  const mnemonic = Mnemonic.fromPhrase(clean);
  const root = HDNodeWallet.fromMnemonic(mnemonic, EVM_PATH);
  const out = [];
  for (let i = 0; i < count; i++) {
    out.push({ index: i, address: root.deriveChild(i).address });
  }
  return out;
};

export const derivationPath = (index) => `${EVM_PATH}/${index}`;
