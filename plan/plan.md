# Cofre Cripto — Verificador de Saldos de Carteiras

Um painel pessoal que recebe centenas ou milhares de carteiras de Bitcoin, Ethereum (com tokens) e Solana coladas de uma vez, consulta o saldo de cada uma aos poucos e mostra o total em dólar.
Cada carteira aparece com um status claro (**Com saldo**, **Zerada** ou **Inválida**), e as que têm saldo têm um botão para revelar a frase/chave que você digitou.

## Para quem é
Uso pessoal de uma única pessoa com muitas carteiras que quer descobrir, num lugar só e protegido por login, quais têm dinheiro, quanto há em cada uma e o total.

## Serviços usados para consultar saldos
| Rede | Serviço | Precisa de chave? |
|---|---|---|
| Bitcoin | mempool.space (Blockstream como reserva) | Não |
| Ethereum + tokens ERC‑20 | **Alchemy** (plano gratuito) | Sim, chave gratuita |
| Solana + tokens SPL | **Helius** (plano gratuito) | Sim, chave gratuita |
| Preços em US$ | CoinGecko (plano gratuito) | Não |

- As chaves da Alchemy e da Helius são gratuitas: basta criar conta em alchemy.com e helius.dev. Durante a construção elas serão pedidas num cartão seguro (nunca no chat).
- Sem essas chaves o app funciona com serviços públicos sem chave (nós públicos de Ethereum e Solana), porém bem mais devagar e mostrando só o saldo da moeda principal (ETH/SOL), sem os tokens.
- A fila de consulta respeita o limite gratuito de cada serviço e espera sozinha quando ele é atingido.

## Funcionalidades e experiência
- **Login protegido**: e-mail + senha ou Google. Só a conta do dono entra; novos cadastros ficam bloqueados.
- **Senha do cofre**: além do login, uma segunda senha definida por você, usada para proteger as frases/chaves guardadas. Ela nunca sai do navegador e não pode ser recuperada.
- **Importação em massa (pelo menos 1.000 por vez)**: colar uma lista, um item por linha, ou enviar .txt/.csv. Cada linha é reconhecida automaticamente:
  - frase de 12 ou 24 palavras → gera os endereços de Bitcoin, Ethereum e Solana;
  - chave privada (formato Ethereum, Bitcoin WIF ou Solana) → gera o endereço correspondente;
  - endereço público Bitcoin, Ethereum ou Solana → vai direto para a rede certa;
  - qualquer outra coisa → entra na lista com status **Inválida**.
  - Linhas repetidas são unidas numa só.
- **Prévia antes de salvar**: resumo (ex.: "1.000 linhas → 600 frases, 50 chaves, 300 endereços, 50 inválidas"), nome do lote e confirmação.
- **Fila de consulta gradual em segundo plano**, com barra de progresso (lidas / faltam / tempo estimado), pausar e retomar. Continua com o app fechado.
- **Lista de carteiras**, uma linha por item colado, com:
  - nº da linha original no lote e o endereço (ou endereços) gerado(s);
  - status: **Com saldo** (mostra o valor em US$ e as quantidades), **Zerada** (mostra "Zero") ou **Inválida** (mostra "Inválida"); enquanto não foi lida mostra "Na fila";
  - nas carteiras **Com saldo**, o botão **"Ver chave"**: pede a senha do cofre e mostra a frase/chave exata que você digitou, com botão de copiar.
- **Filtro por status**: Com saldo / Zerada / Inválida (e Todas), com o contador de cada um. Também há busca, filtro por rede e por lote, e ordenação por valor.
- **Painel consolidado em US$**: total geral, por rede e por moeda/token, com gráfico de distribuição. O total vai subindo conforme a fila anda.
- **Detalhe da carteira**: cada endereço com seus tokens, quantidades e valores.
- Remover itens ou um lote inteiro; atualizar saldos recolocando tudo (ou só as com saldo) na fila.
- **Modo privacidade**: oculta os valores com um toque.

## Fluxo do usuário
1. Entra com login; na primeira vez cria a senha do cofre.
2. Clica em "Importar carteiras", cola a lista ou envia o arquivo.
3. Confere a prévia, dá nome ao lote e confirma.
4. Acompanha a barra de progresso; o total e os contadores de status vão se atualizando.
5. Filtra por **Com saldo**, abre a carteira ou clica em **"Ver chave"**, digita a senha do cofre e copia a frase.

## Visual e sensação
Painel escuro, sóbrio e "financeiro", números grandes e legíveis. Status com cores fortes (verde = Com saldo, cinza = Zerada, vermelho = Inválida) e cores por rede (laranja BTC, azul ETH, roxo SOL) como acentos. Progresso da fila sempre visível. Funciona bem no celular e no computador; listas de milhares de linhas rolam sem travar.

## Fases
**Fase 1 — MVP (construído agora)**
- Login do dono e senha do cofre; importação em massa com reconhecimento de frases, chaves privadas e endereços BTC/ETH/SOL; prévia e lotes; fila gradual com progresso e pausa; saldos de BTC, ETH + tokens e SOL + tokens; preços em US$; status Com saldo / Zerada / Inválida com filtro e contadores; botão "Ver chave"; painel consolidado; detalhe da carteira; modo privacidade.

**Fase 2**
- Exportar a lista (com status e saldos) em planilha.
- Mais redes compatíveis com Ethereum (Polygon, BNB, Arbitrum, Base).
- Histórico do patrimônio total ao longo do tempo.

**Fase 3**
- Alertas por e-mail quando alguma carteira mudar de saldo.
- Lançamento manual de saldos de corretoras.
- Registro de compras para calcular lucro/prejuízo.

## Premissas
- **Como as frases/chaves ficam guardadas**: para o botão "Ver chave" funcionar elas precisam ser guardadas. Elas são trancadas no próprio navegador com a senha do cofre antes de ir para o servidor; o servidor só guarda a versão trancada e não consegue lê-la. Quem esquecer a senha do cofre perde o acesso às frases guardadas (os saldos continuam visíveis).
- O app só lê saldos: não envia nem move cripto.
- **Zerada** = todos os endereços gerados pela frase/chave têm saldo zero em todas as redes. **Com saldo** = qualquer valor maior que zero, mesmo de um token sem cotação.
- Para cada frase são verificados os 5 primeiros endereços de cada rede, no padrão das carteiras populares (MetaMask, Phantom, Trust, Electrum/Ledger para BTC).
- Com 1.000 carteiras a leitura completa pode levar de minutos a algumas horas, conforme os limites gratuitos. Tokens sem cotação aparecem só com a quantidade.
- Chaves gratuitas recomendadas: Alchemy (Ethereum) e Helius (Solana); Bitcoin e preços sem chave.
- Valores só em dólar (US$); interface em português.
- Um único usuário (o dono); a primeira conta criada vira a dona e novos cadastros são bloqueados.
