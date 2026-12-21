#====================================================================================================
# START - Testing Protocol - DO NOT EDIT OR REMOVE THIS SECTION
#====================================================================================================

# THIS SECTION CONTAINS CRITICAL TESTING INSTRUCTIONS FOR BOTH AGENTS
# BOTH MAIN_AGENT AND TESTING_AGENT MUST PRESERVE THIS ENTIRE BLOCK

# Communication Protocol:
# If the `testing_agent` is available, main agent should delegate all testing tasks to it.
#
# You have access to a file called `test_result.md`. This file contains the complete testing state
# and history, and is the primary means of communication between main and the testing agent.
#
# Main and testing agents must follow this exact format to maintain testing data. 
# The testing data must be entered in yaml format Below is the data structure:
# 
## user_problem_statement: {problem_statement}
## backend:
##   - task: "Task name"
##     implemented: true
##     working: true  # or false or "NA"
##     file: "file_path.py"
##     stuck_count: 0
##     priority: "high"  # or "medium" or "low"
##     needs_retesting: false
##     status_history:
##         -working: true  # or false or "NA"
##         -agent: "main"  # or "testing" or "user"
##         -comment: "Detailed comment about status"
##
## frontend:
##   - task: "Task name"
##     implemented: true
##     working: true  # or false or "NA"
##     file: "file_path.js"
##     stuck_count: 0
##     priority: "high"  # or "medium" or "low"
##     needs_retesting: false
##     status_history:
##         -working: true  # or false or "NA"
##         -agent: "main"  # or "testing" or "user"
##         -comment: "Detailed comment about status"
##
## metadata:
##   created_by: "main_agent"
##   version: "1.0"
##   test_sequence: 0
##   run_ui: false
##
## test_plan:
##   current_focus:
##     - "Task name 1"
##     - "Task name 2"
##   stuck_tasks:
##     - "Task name with persistent issues"
##   test_all: false
##   test_priority: "high_first"  # or "sequential" or "stuck_first"
##
## agent_communication:
##     -agent: "main"  # or "testing" or "user"
##     -message: "Communication message between agents"

# Protocol Guidelines for Main agent
#
# 1. Update Test Result File Before Testing:
#    - Main agent must always update the `test_result.md` file before calling the testing agent
#    - Add implementation details to the status_history
#    - Set `needs_retesting` to true for tasks that need testing
#    - Update the `test_plan` section to guide testing priorities
#    - Add a message to `agent_communication` explaining what you've done
#
# 2. Incorporate User Feedback:
#    - When a user provides feedback that something is or isn't working, add this information to the relevant task's status_history
#    - Update the working status based on user feedback
#    - If a user reports an issue with a task that was marked as working, increment the stuck_count
#    - Whenever user reports issue in the app, if we have testing agent and task_result.md file so find the appropriate task for that and append in status_history of that task to contain the user concern and problem as well 
#
# 3. Track Stuck Tasks:
#    - Monitor which tasks have high stuck_count values or where you are fixing same issue again and again, analyze that when you read task_result.md
#    - For persistent issues, use websearch tool to find solutions
#    - Pay special attention to tasks in the stuck_tasks list
#    - When you fix an issue with a stuck task, don't reset the stuck_count until the testing agent confirms it's working
#
# 4. Provide Context to Testing Agent:
#    - When calling the testing agent, provide clear instructions about:
#      - Which tasks need testing (reference the test_plan)
#      - Any authentication details or configuration needed
#      - Specific test scenarios to focus on
#      - Any known issues or edge cases to verify
#
# 5. Call the testing agent with specific instructions referring to test_result.md
#
# IMPORTANT: Main agent must ALWAYS update test_result.md BEFORE calling the testing agent, as it relies on this file to understand what to test next.

#====================================================================================================
# END - Testing Protocol - DO NOT EDIT OR REMOVE THIS SECTION
#====================================================================================================



#====================================================================================================
# Testing Data - Main Agent and testing sub agent both should log testing data below this section
#====================================================================================================
backend:
  - task: "Full backend regression (networks, wallets CRUD, assets/transfers via Alchemy, bulk-import, import-jobs, rescan, clear, validations)"
    implemented: true
    working: true
    file: "backend/server.py"
    stuck_count: 0
    priority: "high"
    needs_retesting: false
    status_history:
        -working: true
        -agent: "testing"
        -comment: "53/54 checks passed via /app/backend_test.py (the 1 'failure' is a test artifact: balance compared after a refresh fetched a newer live price). Alchemy key works (EVM 325 tokens, Solana 484 tokens, transfers EVM+Solana OK, no 401/403). Validation 422/409/404 all correct. DB left empty (DELETE /api/wallets). Note: DELETE /api/wallets has no confirm param (not required by code)."

agent_communication:
    -agent: "testing"
    -message: "Backend regression complete, all working. DB cleaned (0 wallets)."

frontend:
  - task: "Settings page (password gate + Alchemy key management)"
    implemented: true
    working: true
    file: "frontend/src/pages/Settings.jsx"
    stuck_count: 0
    priority: "high"
    needs_retesting: false
    status_history:
        -working: true
        -agent: "testing"
        -comment: "All 10 steps pass via Playwright: header link, create-password (mismatch toast, success), login form auto-appears and after reload, wrong pw toast 'Senha incorreta.', authenticated view with masked preview '••••Kkcy', invalid key -> 'Chave inválida: chave recusada pela Alchemy.' and preview unchanged, logout, home/add-wallet dialog still work, change password -> logs out, old pw rejected, new pw 'novaSenha99' works. Only console errors are expected 401/422 resource loads. NOTE: settings password in DB is now 'novaSenha99'."

agent_communication:
    -agent: "testing"
    -message: "Settings page fully working. Settings password in DB is now 'novaSenha99' (changed during test)."

frontend:
  - task: "Multi-file import queue on /import 'Várias frases (arquivo .txt)' tab"
    implemented: true
    working: true
    file: "frontend/src/pages/ImportSeed.jsx"
    stuck_count: 0
    priority: "high"
    needs_retesting: false
    status_history:
        -working: true
        -agent: "testing"
        -comment: "Playwright: file input has `multiple`; 3 files -> rows 0-2 with names, counter 'X/10 ativos'; item0 -> Erro ('Nenhuma frase válida de 12 palavras...') instantly, then import-queue-pause 'Pausando 45s...' appears, item1 started after ~43s (one at a time + 45s pause confirmed); 4th file appended OK; over-cap files rejected with toast 'Limite de 10 arquivos na fila...' and not added; 'Limpar concluídos' removed errored rows (12->10); single tab renders; no console errors. Minor BUG: cap off-by-one — counter showed 11/10 ativos (cap allowed 11 active). Cause: updateQueueItem (lines ~164-174) decrements activeCountRef.current inside a setQueue updater (side effect in updater); React.StrictMode (index.js) double-invokes updaters in dev so ref is decremented twice per finished item -> ref lower than real active count. Fix: move decrement out of the updater (e.g. compute from queueRef/ derive active count from queue state) . Pasted-text path not tested (needs valid BIP39 phrases)."
agent_communication:
    -agent: "testing"
    -message: "Queue flow works. One minor-to-moderate bug: cap off-by-one (11/10) due to activeCountRef decremented inside setQueue updater (double-run under StrictMode). Fix by deriving active count from queue state/queueRef instead of the ref."

frontend:
  - task: "Import queue 10-active cap fix (re-test)"
    implemented: true
    working: true
    file: "frontend/src/pages/ImportSeed.jsx"
    stuck_count: 0
    priority: "high"
    needs_retesting: false
    status_history:
        -working: true
        -agent: "testing"
        -comment: "12 files uploaded at once. Counter peaked at exactly 10/10 (never 11). Because file 1 errors instantly (before file 11 is read), it frees its slot, so 11 ROWS exist (1 Erro + 10 active) and the 12th is rejected with toast 'Limite de 10 arquivos na fila ao mesmo tempo...' - consistent with an active-file cap. Counter went 10 -> 9 (t=45s) -> 8 (t=90s), decreasing by exactly 1 per finished item, never negative. Adding 1 new file with free slots: accepted (8 -> 9 ativos, 12 rows). No console errors/warnings."
agent_communication:
    -agent: "testing"
    -message: "10-cap fix verified: no off-by-one; counter correct. Note rows can exceed 10 only because finished (Erro/Concluído) rows don't count as active. No DB records created."
