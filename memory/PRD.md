# PRD – Painel de Carteiras Cripto
Problema (pt-BR): "tenho muitas carteiras de criptomoedas". Decisão: usar Alchemy, consultar somente o que ela entrega, sem inventar dados.

## Stack
FastAPI + MongoDB + React (react-query, shadcn, ethers.js p/ derivação BIP39/BIP32). Chave ALCHEMY_API_KEY só no backend. Sem login (uso individual).

## Implementado
### 2026-12-20
- CRUD de carteiras manuais (EVM ou Solana), redes suportadas: Ethereum, Base, Arbitrum, Optimism, Polygon, BNB, Avalanche, Solana.
- Ativos por carteira (Alchemy Portfolio API, cache 5 min), movimentações (EVM Transfers by Wallet máx 5 redes; Solana getTransactionsForAddress), painel consolidado.

### 2026-12-21 — Importação por frase de recuperação (12 palavras)
- /import: usuário cola a frase (processada só no navegador via ethers.js; NUNCA enviada/guardada no backend) + quantidade (até 2.000) → deriva endereços EVM (m/44'/60'/0'/0/i) e envia só os endereços+índice para POST /api/wallets/bulk-import.
- Backend cria um job em segundo plano (asyncio.create_task) que verifica saldo em lote na Alchemy (chunking respeitando limites reais: máx 3 endereços E máx 20 combinações endereço×rede por chamada), grava balance_usd/derivation_index/source em cada carteira; polling via GET /api/import-jobs/{id}.
- /wallets: tabela paginada (50/página, sort balance_usd desc com tiebreaker id) de TODAS as carteiras (saldo zero incluso), botão "Verificar saldos" (POST /api/wallets/rescan, sem cap de 2000) e "Limpar carteiras" (DELETE /api/wallets, apaga wallets+asset_cache+import_jobs — ação destrutiva só via botão com confirmação).
- Clique numa linha com saldo > 0 abre modal (WalletPhraseModal) com endereço + caminho de derivação; a frase de 12 palavras só é exibida se a carteira for de importação por frase (source=seed_import) E o endereço re-derivado da frase salva em sessionStorage bater com o da carteira — carteiras manuais ou de outra frase mostram "frase não disponível" (bug crítico de vazamento corrigido em 2026-12-21).
- Frase fica em sessionStorage (só nesta aba, até fechar ou limpar).
- Testado via testing_agent (iteration_1, iteration_2): 28 testes backend passando; corrigido após o 2º round: vazamento de frase entre carteiras, paginação instável (tiebreaker id), rescan sem cap, poll() sem try/catch, texto "copiada".
- Usuário pediu campo próprio para trocar a chave Alchemy sem ajuda do agente — direcionado para o recurso nativo "Editar segredos" da plataforma (não construímos campo próprio por segurança).

## Backlog
- P1: Login (painel hoje é aberto a quem tiver a URL).
- P2: Labels diferenciados por frase importada (hoje sempre "Conta N", duas importações colidem no nome); iniciar verificação automática ao adicionar carteira manual; preço em BRL; Bitcoin/Litecoin via outra fonte; ocultar tokens spam.
