import os
from typing import List, Dict, Any, Optional
from google.oauth2 import service_account
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError
from app.core.config import settings

# Escopos modulares
DIRECTORY_SCOPES = ['https://www.googleapis.com/auth/admin.directory.user.readonly']
GMAIL_DELEGATE_SCOPES = [
    'https://www.googleapis.com/auth/gmail.settings.basic',
    'https://www.googleapis.com/auth/gmail.settings.sharing'
]
GMAIL_READ_SCOPES = ['https://www.googleapis.com/auth/gmail.modify']

ALL_SCOPES = DIRECTORY_SCOPES + GMAIL_DELEGATE_SCOPES + GMAIL_READ_SCOPES

class GoogleWorkspaceService:
    @staticmethod
    def _resolve_cert_path() -> str:
        cert_path = settings.GOOGLE_SERVICE_ACCOUNT_FILE
        if os.path.exists(cert_path):
            return cert_path
        # Fallback para desenvolvimento local ou caminhos relativos no Windows
        base_dir = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
        local_cert = os.path.join(base_dir, "credentials", "service_account.json")
        if os.path.exists(local_cert):
            return local_cert
        rel_cert = os.path.abspath(os.path.join("credentials", "service_account.json"))
        if os.path.exists(rel_cert):
            return rel_cert
        return cert_path

    @staticmethod
    def is_configured() -> Dict[str, Any]:
        """Verifica se o arquivo de credenciais da conta de serviço existe e é legível."""
        cert_path = GoogleWorkspaceService._resolve_cert_path()
        exists = os.path.exists(cert_path)
        return {
            "configured": exists,
            "path": cert_path,
            "admin_email": settings.GOOGLE_ADMIN_EMAIL,
            "domain": settings.GOOGLE_WORKSPACE_DOMAIN
        }

    @staticmethod
    def get_credentials(impersonated_user: Optional[str] = None, required_scopes: Optional[List[str]] = None):
        """Obtém as credenciais personificando um usuário ou admin."""
        cert_path = GoogleWorkspaceService._resolve_cert_path()
        if not os.path.exists(cert_path):
            raise FileNotFoundError(f"Arquivo de credencial não encontrado em: {cert_path}")
        
        target_user = impersonated_user or settings.GOOGLE_ADMIN_EMAIL
        scopes_to_use = required_scopes or (DIRECTORY_SCOPES + GMAIL_DELEGATE_SCOPES)
        creds = service_account.Credentials.from_service_account_file(
            cert_path,
            scopes=scopes_to_use,
            subject=target_user
        )
        return creds

    @staticmethod
    def list_domain_users(query: Optional[str] = None, max_results: int = 500) -> List[Dict[str, str]]:
        """Lista todos os usuários do domínio do Google Workspace usando Admin SDK Directory API com paginação."""
        try:
            creds = GoogleWorkspaceService.get_credentials(settings.GOOGLE_ADMIN_EMAIL, required_scopes=DIRECTORY_SCOPES)
            service = build('admin', 'directory_v1', credentials=creds)
            
            formatted_users = []
            page_token = None

            while True:
                req_params = {
                    'customer': 'my_customer',
                    'maxResults': 100,
                    'orderBy': 'email'
                }
                if query:
                    req_params['query'] = f"email:{query}* OR name:{query}*"
                if page_token:
                    req_params['pageToken'] = page_token
                
                results = service.users().list(**req_params).execute()
                users = results.get('users', [])
                
                for u in users:
                    primary_email = u.get('primaryEmail', '')
                    full_name = u.get('name', {}).get('fullName', primary_email)
                    is_suspended = u.get('suspended', False)
                    formatted_users.append({
                        "email": primary_email,
                        "name": full_name,
                        "suspended": is_suspended
                    })
                
                page_token = results.get('nextPageToken')
                if not page_token:
                    break

            return formatted_users
        except HttpError as err:
            raise Exception(f"Erro ao comunicar com Google Admin Directory API: {err.reason if hasattr(err, 'reason') else str(err)}")
        except Exception as e:
            raise Exception(f"Erro ao obter lista de usuários do Google: {str(e)}")

    @staticmethod
    def list_delegates(delegator_email: str) -> List[Dict[str, Any]]:
        """
        Lista todos os delegados de uma conta de e-mail específica.
        Personifica o delegator_email para consultar seus delegados no Gmail API.
        """
        try:
            creds = GoogleWorkspaceService.get_credentials(impersonated_user=delegator_email)
            service = build('gmail', 'v1', credentials=creds)
            
            delegates_res = service.users().settings().delegates().list(userId='me').execute()
            delegates_list = delegates_res.get('delegates', [])
            
            return [
                {
                    "delegateEmail": d.get("delegateEmail"),
                    "verificationStatus": d.get("verificationStatus", "accepted") # accepted, pending, expired, rejected
                }
                for d in delegates_list
            ]
        except HttpError as err:
            raise Exception(f"Erro Gmail API ao listar delegados de {delegator_email}: {err.reason if hasattr(err, 'reason') else str(err)}")
        except Exception as e:
            raise Exception(f"Erro ao listar delegados: {str(e)}")

    @staticmethod
    def add_delegate(delegator_email: str, delegatee_email: str) -> Dict[str, Any]:
        """
        Adiciona uma delegação no Gmail.
        Conta 'delegator_email' dá acesso para 'delegatee_email'.
        """
        try:
            creds = GoogleWorkspaceService.get_credentials(impersonated_user=delegator_email, required_scopes=GMAIL_DELEGATE_SCOPES)
            service = build('gmail', 'v1', credentials=creds)
            
            body = {
                "delegateEmail": delegatee_email,
                "verificationStatus": "accepted"
            }
            result = service.users().settings().delegates().create(userId='me', body=body).execute()
            return result
        except HttpError as err:
            # Se já existir a delegação, não lança erro fatal
            if err.resp.status in [400, 409] and "already" in str(err).lower():
                return {"delegateEmail": delegatee_email, "verificationStatus": "accepted", "alreadyExists": True}
            raise Exception(f"Erro Gmail API ao criar delegação: {err.reason if hasattr(err, 'reason') else str(err)}")
        except Exception as e:
            raise Exception(f"Erro ao criar delegação no Gmail: {str(e)}")

    @staticmethod
    def remove_delegate(delegator_email: str, delegatee_email: str) -> bool:
        """
        Remove o delegado 'delegatee_email' da conta 'delegator_email'.
        """
        try:
            creds = GoogleWorkspaceService.get_credentials(impersonated_user=delegator_email, required_scopes=GMAIL_DELEGATE_SCOPES)
            service = build('gmail', 'v1', credentials=creds)
            
            service.users().settings().delegates().delete(userId='me', delegateEmail=delegatee_email).execute()
            return True
        except HttpError as err:
            raise Exception(f"Erro Gmail API ao revogar delegação: {err.reason if hasattr(err, 'reason') else str(err)}")
        except Exception as e:
            raise Exception(f"Erro ao remover delegação no Gmail: {str(e)}")

    @staticmethod
    def get_forwarding_settings(account_email: str) -> Dict[str, Any]:
        """
        Retorna as configurações atuais de auto-forwarding e a lista de endereços de encaminhamento.
        """
        try:
            creds = GoogleWorkspaceService.get_credentials(impersonated_user=account_email, required_scopes=GMAIL_DELEGATE_SCOPES)
            service = build('gmail', 'v1', credentials=creds)

            # Obter status do encaminhamento automático
            auto_fw = service.users().settings().getAutoForwarding(userId='me').execute()
            
            # Obter lista de endereços cadastrados
            fw_addresses_res = service.users().settings().forwardingAddresses().list(userId='me').execute()
            addresses = fw_addresses_res.get('forwardingAddresses', [])

            return {
                "account_email": account_email,
                "auto_forwarding": {
                    "enabled": auto_fw.get("enabled", False),
                    "emailAddress": auto_fw.get("emailAddress", ""),
                    "disposition": auto_fw.get("disposition", "leaveInInbox")
                },
                "forwarding_addresses": addresses
            }
        except HttpError as err:
            raise Exception(f"Erro Gmail API ao consultar encaminhamento de {account_email}: {err.reason if hasattr(err, 'reason') else str(err)}")
        except Exception as e:
            raise Exception(f"Erro ao obter configurações de encaminhamento: {str(e)}")

    @staticmethod
    def add_forwarding_address(account_email: str, forwarding_email: str) -> Dict[str, Any]:
        """
        Cadastra um novo endereço de encaminhamento na conta de e-mail.
        """
        try:
            creds = GoogleWorkspaceService.get_credentials(impersonated_user=account_email, required_scopes=GMAIL_DELEGATE_SCOPES)
            service = build('gmail', 'v1', credentials=creds)

            body = {
                "forwardingEmail": forwarding_email
            }
            try:
                res = service.users().settings().forwardingAddresses().create(userId='me', body=body).execute()
                return res
            except HttpError as err:
                if err.resp.status in [400, 409] and ("already" in str(err).lower() or "exists" in str(err).lower()):
                    return {"forwardingEmail": forwarding_email, "verificationStatus": "accepted", "alreadyExists": True}
                raise err
        except HttpError as err:
            raise Exception(f"Erro Gmail API ao cadastrar endereço de encaminhamento: {err.reason if hasattr(err, 'reason') else str(err)}")
        except Exception as e:
            raise Exception(f"Erro ao cadastrar endereço de encaminhamento: {str(e)}")

    @staticmethod
    def enable_auto_forwarding(account_email: str, forwarding_email: str, disposition: str = "leaveInInbox") -> Dict[str, Any]:
        """
        Ativa o encaminhamento automático de e-mails da conta 'account_email' para 'forwarding_email'.
        Garante que o endereço esteja cadastrado e ativa com disposition (padrão leaveInInbox).
        """
        try:
            # 1. Garantir que o endereço de encaminhamento está cadastrado
            GoogleWorkspaceService.add_forwarding_address(account_email, forwarding_email)

            # 2. Ativar o auto-forwarding
            creds = GoogleWorkspaceService.get_credentials(impersonated_user=account_email, required_scopes=GMAIL_DELEGATE_SCOPES)
            service = build('gmail', 'v1', credentials=creds)

            body = {
                "enabled": True,
                "emailAddress": forwarding_email,
                "disposition": disposition
            }
            result = service.users().settings().updateAutoForwarding(userId='me', body=body).execute()
            return result
        except HttpError as err:
            raise Exception(f"Erro Gmail API ao ativar encaminhamento: {err.reason if hasattr(err, 'reason') else str(err)}")
        except Exception as e:
            raise Exception(f"Erro ao ativar encaminhamento automático: {str(e)}")

    @staticmethod
    def disable_auto_forwarding(account_email: str, remove_address: bool = False, forwarding_email: Optional[str] = None) -> Dict[str, Any]:
        """
        Desativa o encaminhamento automático na conta 'account_email'.
        Opcionalmente pode remover o endereço de encaminhamento cadastrado.
        """
        try:
            creds = GoogleWorkspaceService.get_credentials(impersonated_user=account_email, required_scopes=GMAIL_DELEGATE_SCOPES)
            service = build('gmail', 'v1', credentials=creds)

            body = {
                "enabled": False
            }
            result = service.users().settings().updateAutoForwarding(userId='me', body=body).execute()

            if remove_address and forwarding_email:
                try:
                    service.users().settings().forwardingAddresses().delete(userId='me', forwardingEmail=forwarding_email).execute()
                except Exception:
                    pass

            return result
        except HttpError as err:
            raise Exception(f"Erro Gmail API ao desativar encaminhamento: {err.reason if hasattr(err, 'reason') else str(err)}")
        except Exception as e:
            raise Exception(f"Erro ao desativar encaminhamento automático: {str(e)}")

    @staticmethod
    def delete_forwarding_address(account_email: str, forwarding_email: str) -> bool:
        """
        Remove um endereço de encaminhamento da lista de endereços permitidos.
        """
        try:
            creds = GoogleWorkspaceService.get_credentials(impersonated_user=account_email, required_scopes=GMAIL_DELEGATE_SCOPES)
            service = build('gmail', 'v1', credentials=creds)

            service.users().settings().forwardingAddresses().delete(userId='me', forwardingEmail=forwarding_email).execute()
            return True
        except HttpError as err:
            raise Exception(f"Erro Gmail API ao remover endereço de encaminhamento: {err.reason if hasattr(err, 'reason') else str(err)}")
        except Exception as e:
            raise Exception(f"Erro ao remover endereço de encaminhamento: {str(e)}")
