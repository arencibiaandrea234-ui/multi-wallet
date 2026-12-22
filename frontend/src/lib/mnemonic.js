import { Mnemonic, HDNodeWallet } from "ethers";
import { derivePath } from "ed25519-hd-key";
import { getPublicKey } from "@noble/ed25519";
import bs58 from "bs58";

const EVM_PATH = "m/44'/60'/0'/0";
const solanaPath = (index) => `m/44'/501'/${index}'/0'`;

export const deriveSolanaAddressAt = (phrase, index) => {
  try {
    const clean = phrase.trim().toLowerCase().split(/\s+/).join(" ");
    const seedHex = Mnemonic.fromPhrase(clean).computeSeed().slice(2);
    const { key } = derivePath(solanaPath(index), seedHex);
    return bs58.encode(getPublicKey(key));
  } catch {
    return null;
  }
};

export const deriveSolanaAddresses = (phrase, count) => {
  const out = [];
  for (let i = 0; i < count; i++) out.push({ index: i, address: deriveSolanaAddressAt(phrase, i) });
  return out;
};

export const solanaDerivationPath = (index) => solanaPath(index);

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

export const deriveEvmAddressAt = (phrase, index) => {
  try {
    const clean = phrase.trim().toLowerCase().split(/\s+/).join(" ");
    const mnemonic = Mnemonic.fromPhrase(clean);
    const root = HDNodeWallet.fromMnemonic(mnemonic, EVM_PATH);
    return root.deriveChild(index).address;
  } catch {
    return null;
  }
};

export const derivationPath = (index) => `${EVM_PATH}/${index}`;

export const splitPhraseLines = (text) =>
  text
    .split(/\r?\n/)
    .map((l) => l.trim().toLowerCase().split(/\s+/).filter(Boolean).join(" "))
    .filter(Boolean);

