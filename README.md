# Delega ATL - Gestor de Delegações & Encaminhamentos Google Workspace 🚀

Aplicação conteinerizada em **Docker** (FastAPI + SQLite + Google Workspace APIs) para gerenciar **Delegações de Caixa de Entrada** e **Encaminhamentos Automáticos de E-mails do Gmail** no Google Workspace de forma manual ou **100% automatizada via integração com o Hermes**.

---

## 🔑 Credenciais Padrão de Acesso

- **URL de Acesso:** [http://localhost:3000](http://localhost:3000) *(ou `http://<IP_DA_MAQUINA>:3000`)*
- **Usuário:** `suporte`
- **Senha:** `Atl@Fr3dS0uz@1`

*(Estas credenciais de administrador são criadas automaticamente na primeira inicialização da aplicação).*

---

## 🏗️ Como a Aplicação Funciona com o Hermes

O **Hermes** (que roda na máquina na porta `8000`) captura solicitações de férias, licenças e afastamentos e envia diretamente para o **Delega ATL** (porta `3000`) através de um Webhook HTTP.

```
[ Hermes (Porta 8000) ]
        │
        ▼ HTTP POST (/api/webhook/hermes)
[ Delega ATL (Porta 3000) ]
        │
        ├─► 1. Mapeia nomes ("EMILY WEISS" -> "emily.weiss@atl.com.br")
        ├─► 2. Se data/hora de Início chegou:
        │       ├─► Aplica Delegação no Gmail (se selecionado)
        │       └─► Ativa Encaminhamento Automático no Gmail (se selecionado)
        └─► 3. Scheduler em Background monitora:
                └─► Ao expirar a data/hora de Fim:
                        ├─► Revoga Delegação no Gmail
                        └─► Desativa Encaminhamento Automático no Gmail
```

---

## 📡 Como o Hermes Envia Solicitações para o Delega ATL

O Hermes deve fazer uma chamada **HTTP POST** para:
- **URL:** `http://localhost:3000/api/webhook/hermes` *(ou `http://192.168.100.29:3000/api/webhook/hermes`)*
- **Headers:** `{"Content-Type": "application/json"}`

### Exemplo 1: Payload Estruturado em JSON (Recomendado)

Você pode configurar para ativar **Delegação**, **Encaminhamento** ou **Ambos**:

```json
{
  "delegator_name": "EMILY WEISS",
  "delegatee_name": "LIA ISABEL",
  "start_time": "09/09/2026 08:00",
  "end_time": "25/09/2026 18:00",
  "period_reason": "Férias",
  "action_type": "BOTH",
  "enable_forwarding": true,
  "enable_delegation": true,
  "forwarding_email": "lia.isabel@atl.com.br",
  "spreadsheet_url": "https://docs.google.com/spreadsheets/d/1de9SROkfuoOBND9HRVv82Lj6sCuIpeg4tHM5VNn4X1U/edit"
}
```

#### Parâmetros do Payload:
| Campo | Tipo | Descrição |
| :--- | :--- | :--- |
| `delegator_name` / `delegator_email` | string | Nome completo ou e-mail da pessoa que sai (conta de origem). |
| `delegatee_name` / `delegatee_email` | string | Nome completo ou e-mail da pessoa que assume (conta de destino). |
| `start_time` | string | Data e hora de início (`DD/MM/YYYY HH:MM` ou ISO `YYYY-MM-DDTHH:MM`). |
| `end_time` | string | Data e hora de término (`DD/MM/YYYY HH:MM` ou ISO `YYYY-MM-DDTHH:MM`). |
| `action_type` | string | `"DELEGATION"` (padrão), `"FORWARDING"` ou `"BOTH"` (ambos). |
| `enable_forwarding` | boolean | `true` para ativar encaminhamento automático no Gmail. |
| `enable_delegation` | boolean | `true` para conceder delegação de acesso no Gmail (padrão: `true`). |
| `forwarding_email` | string | *(Opcional)* E-mail de encaminhamento caso diferente do `delegatee_email`. |
| `period_reason` | string | Motivo do agendamento (ex: `"Férias"`, `"Licença Maternidade"`). |
| `spreadsheet_url` | string | *(Opcional)* Link da planilha de controle/RH. |
| `notes` | string | *(Opcional)* Observações internas. |

---

### Exemplo 2: Enviando o Texto Bruto da Mensagem (`raw_email_body`)

O Delega ATL possui inteligência para extrair automaticamente remetente, destinatário, datas, horários e o tipo de solicitação:

```json
{
  "raw_email_body": "DELEGAÇÃO E ENCAMINHAMENTO\nPrezados,\nPeriodo: Ferias\nTipo: AMBOS\nDe: EMILY WEISS\nPara: LIA ISABEL\nInício: 09/09/2026 08:00\nFim: 25/09/2026 18:00\nPlanilha: https://docs.google.com/spreadsheets/d/1de9SROkfuoOBND9HRVv82Lj6sCuIpeg4tHM5VNn4X1U/edit"
}
```

- **Palavras-chave detectadas:**
  - `DELEGAÇÃO` ou `Tipo: DELEGAÇÃO`: Agenda somente delegação de caixa.
  - `ENCAMINHAMENTO` ou `Tipo: ENCAMINHAMENTO`: Agenda somente encaminhamento de e-mails.
  - `AMBOS` ou `DELEGAÇÃO E ENCAMINHAMENTO`: Agenda ambos simultaneamente.

---

## 🖥️ Telas e Recursos do Sistema

1. **Delegações Gmail (`/delegations`):**
   - Lista todas as contas do domínio do Google Workspace.
   - Consulta em tempo real quais delegados possuem acesso à caixa selecionada.
   - Concessão e revogação manual de delegações instantaneamente.
   - Atalho rápido para ir direto à configuração de encaminhamento da conta.

2. **Encaminhamentos Gmail (`/forwarding`):**
   - Consulta o status de **auto-forwarding** de qualquer conta do domínio.
   - Mostra se está ativo, o endereço de destino atual e a política de disposição da mensagem original (`leaveInInbox`, `archive`, `trash`, `markRead`).
   - Botão **"Ativar Encaminhamento"**: cadastra o e-mail de destino e ativa o redirecionamento imediato no Gmail via API.
   - Botão **"Desativar Encaminhamento"**: desativa o redirecionamento a qualquer momento com 1 clique.
   - Gerenciamento dos endereços de encaminhamento registrados e status de verificação.

3. **Automações & Férias (`/scheduled`):**
   - Painel central de todas as solicitações enviadas pelo Hermes e agendamentos manuais.
   - Badges visuais indicando o tipo de operação: `Delegação`, `Encaminhamento` ou `Delegação + Encaminhamento`.
   - Edição de datas de vigência com sincronização inteligente no Gmail em tempo real.
   - Ações manuais de emergência: **Ativar Agora** e **Encerrar / Revogar**.

4. **Gestão de Usuários (`/users`):**
   - Cadastro e gerenciamento de operadores e administradores que acessam o Delega ATL.

5. **Logs de Auditoria (`/audit-logs`):**
   - Histórico completo e rastreável de todas as ações feitas por usuários e pelo robô `HERMES_WEBHOOK` com data/hora oficial no fuso de Brasília (UTC-3).

6. **Configurações Google (`/settings`):**
   - Diagnóstico visual da conectividade com o Google Workspace e permissões da Service Account.

---

## 🛠️ Configuração Obrigatória no Google Workspace

Para que o Delega ATL consiga delegar caixas, gerenciar encaminhamentos e consultar usuários do domínio:

### 1. Conta de Serviço no Google Cloud
1. Arquivo de credenciais JSON salvo em:
   ```text
   credentials/service_account.json
   ```
2. ID Numérico da Service Account: `117507028692149435600`.

### 2. Autorização no Google Admin Console ([admin.google.com](https://admin.google.com/))
1. Acesse: **Segurança > Controle de acesso e dados > Controles de API > Gerenciar delegação em todo o domínio**.
2. Adicione ou edite o Client ID `117507028692149435600` com os seguintes escopos OAuth:
   ```text
   https://www.googleapis.com/auth/gmail.settings.basic,https://www.googleapis.com/auth/gmail.settings.sharing,https://www.googleapis.com/auth/admin.directory.user.readonly
   ```
3. Salve as permissões.

---

## 🚨 Guia de Recuperação / Migração / Nova Máquina / PC Parou

Se o servidor for reiniciado, mudar de IP ou for migrado para outra máquina/VPN:

### Passo 1: Pré-requisitos
- Docker & Docker Compose instalados.
- Clonar ou copiar a pasta `Auto_delegação/` para a nova máquina.

### Passo 2: Estrutura de Arquivos Essenciais
Verifique se a pasta contém:
```
Auto_delegação/
├── .env                  <-- Configurações de ambiente
├── credentials/
│   └── service_account.json  <-- Chave JSON do Google Cloud
├── data/
│   └── delega_atl.db     <-- Banco de dados SQLite persistente
├── docker-compose.yml
└── Dockerfile
```

### Passo 3: Conferir o arquivo `.env`
Certifique-se de que o `.env` está preenchido corretamente:
```env
SECRET_KEY=delega-atl-super-secret-key-change-in-production-2026
GOOGLE_ADMIN_EMAIL=sistema@atl.com.br
GOOGLE_SERVICE_ACCOUNT_FILE=/app/credentials/service_account.json
GOOGLE_WORKSPACE_DOMAIN=atl.com.br
INITIAL_ADMIN_USERNAME=suporte
INITIAL_ADMIN_PASSWORD=Atl@Fr3dS0uz@1
DATABASE_URL=sqlite:////app/data/delega_atl.db
```

### Passo 4: Subir o Container
No terminal (PowerShell ou Bash) dentro da pasta:
```bash
docker compose up -d --build
```

### Passo 5: Testar Conectividade
1. Abra no navegador: `http://localhost:3000`
2. Teste o endpoint do Hermes:
   ```bash
   curl -X POST http://localhost:3000/api/webhook/hermes -H "Content-Type: application/json" -d "{\"delegator_name\":\"EMILY WEISS\",\"delegatee_name\":\"LIA ISABEL\",\"start_time\":\"09/09/2026 08:00\",\"end_time\":\"25/09/2026 18:00\",\"action_type\":\"BOTH\"}"
   ```
