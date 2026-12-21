# PRD – Painel de Carteiras Cripto
Problema (pt-BR): "tenho muitas carteiras de criptomoedas". Decisão do usuário: usar Alchemy, consultar somente o que ela entrega, sem inventar dados.

## Stack
FastAPI + MongoDB + React (react-query, shadcn). Chave ALCHEMY_API_KEY só no backend (secrets). Sem login (uso individual).

## Implementado (2026-12-20)
- Cadastro/edição/remoção de carteiras (apelido, endereço EVM 0x ou Solana, redes). Bitcoin e similares rejeitados (Alchemy não cobre).
- Redes: Ethereum, Base, Arbitrum, Optimism, Polygon, BNB, Avalanche, Solana.
- Ativos por carteira: Alchemy Portfolio API (tokens/by-address) com metadados e preços USD; cache Mongo de 5 min; total soma apenas ativos com preço.
- Movimentações: EVM via Transfers by Wallet (máx. 5 redes/consulta, paginado); Solana via getTransactionsForAddress (só assinatura/data/status).
- Painel consolidado: total USD, distribuição por rede, cards por carteira, maiores posições.
- Testado: iteration_1 (17/18 backend + frontend); correções aplicadas depois (label em branco, índice único, refresh com estado, detecção Solana no cliente).

## Backlog
- P1: Login (painel hoje é aberto a quem tiver a URL).
- P1: Preço em BRL (Alchemy retorna só USD; exigiria outra fonte).
- P2: Bitcoin/Litecoin via outra fonte; NFTs; histórico de patrimônio ao longo do tempo; ocultar tokens spam.
