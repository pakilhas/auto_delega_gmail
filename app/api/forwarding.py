from typing import Optional
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session
from pydantic import BaseModel
from app.core.database import get_db
from app.models.user import User, AuditLog
from app.api.deps import get_current_user, require_operator
from app.services.google_workspace import GoogleWorkspaceService

router = APIRouter(prefix="/api/forwarding", tags=["Encaminhamento Gmail"])

class ForwardingEnableRequest(BaseModel):
    account_email: str
    forwarding_email: str
    disposition: Optional[str] = "leaveInInbox" # leaveInInbox, archive, trash, markRead

class ForwardingDisableRequest(BaseModel):
    account_email: str
    remove_address: Optional[bool] = False
    forwarding_email: Optional[str] = None

class ForwardingAddressRequest(BaseModel):
    account_email: str
    forwarding_email: str

@router.get("/status")
def get_forwarding_status(
    account_email: str,
    current_user: User = Depends(get_current_user)
):
    """Retorna as configurações de encaminhamento automático e lista de endereços cadastrados de uma conta."""
    email = account_email.strip().lower()
    if not email:
        raise HTTPException(status_code=400, detail="Endereço de e-mail obrigatório.")
    
    try:
        data = GoogleWorkspaceService.get_forwarding_settings(email)
        return data
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))

@router.post("/enable")
def enable_forwarding(
    payload: ForwardingEnableRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_operator)
):
    """Ativa o encaminhamento automático de e-mails para uma conta específica."""
    account = payload.account_email.strip().lower()
    forwarding = payload.forwarding_email.strip().lower()

    if account == forwarding:
        raise HTTPException(status_code=400, detail="A conta de origem e a conta de encaminhamento não podem ser iguais.")

    try:
        result = GoogleWorkspaceService.enable_auto_forwarding(
            account_email=account,
            forwarding_email=forwarding,
            disposition=payload.disposition or "leaveInInbox"
        )

        log = AuditLog(
            performed_by=current_user.username,
            action="ENABLE_FORWARDING",
            delegator_email=account,
            delegatee_email=forwarding,
            details=f"Encaminhamento ativado no Gmail: {account} -> {forwarding} (Disposição: {payload.disposition or 'leaveInInbox'})",
            status="SUCCESS"
        )
        db.add(log)
        db.commit()

        return {
            "status": "success",
            "message": f"Encaminhamento ativado com sucesso! Mensagens recebidas em {account} serão encaminhadas para {forwarding}.",
            "data": result
        }
    except Exception as e:
        log = AuditLog(
            performed_by=current_user.username,
            action="ENABLE_FORWARDING",
            delegator_email=account,
            delegatee_email=forwarding,
            details=f"Falha ao ativar encaminhamento: {str(e)}",
            status="FAILED"
        )
        db.add(log)
        db.commit()
        raise HTTPException(status_code=400, detail=str(e))

@router.post("/disable")
def disable_forwarding(
    payload: ForwardingDisableRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_operator)
):
    """Desativa o encaminhamento automático de e-mails de uma conta."""
    account = payload.account_email.strip().lower()

    try:
        result = GoogleWorkspaceService.disable_auto_forwarding(
            account_email=account,
            remove_address=payload.remove_address or False,
            forwarding_email=payload.forwarding_email
        )

        log = AuditLog(
            performed_by=current_user.username,
            action="DISABLE_FORWARDING",
            delegator_email=account,
            delegatee_email=payload.forwarding_email,
            details=f"Encaminhamento desativado no Gmail para a conta {account}.",
            status="SUCCESS"
        )
        db.add(log)
        db.commit()

        return {
            "status": "success",
            "message": f"Encaminhamento desativado com sucesso para a conta {account}.",
            "data": result
        }
    except Exception as e:
        log = AuditLog(
            performed_by=current_user.username,
            action="DISABLE_FORWARDING",
            delegator_email=account,
            delegatee_email=payload.forwarding_email,
            details=f"Falha ao desativar encaminhamento: {str(e)}",
            status="FAILED"
        )
        db.add(log)
        db.commit()
        raise HTTPException(status_code=400, detail=str(e))

@router.post("/add-address")
def add_forwarding_address(
    payload: ForwardingAddressRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_operator)
):
    """Adiciona um endereço à lista de endereços de encaminhamento da conta."""
    account = payload.account_email.strip().lower()
    forwarding = payload.forwarding_email.strip().lower()

    if account == forwarding:
        raise HTTPException(status_code=400, detail="A conta de origem e o endereço de encaminhamento não podem ser iguais.")

    try:
        result = GoogleWorkspaceService.add_forwarding_address(account, forwarding)

        log = AuditLog(
            performed_by=current_user.username,
            action="ADD_FORWARDING_ADDRESS",
            delegator_email=account,
            delegatee_email=forwarding,
            details=f"Endereço de encaminhamento {forwarding} cadastrado na conta {account}.",
            status="SUCCESS"
        )
        db.add(log)
        db.commit()

        return {
            "status": "success",
            "message": f"Endereço {forwarding} cadastrado com sucesso para {account}.",
            "data": result
        }
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))

@router.post("/remove-address")
def remove_forwarding_address(
    payload: ForwardingAddressRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_operator)
):
    """Remove um endereço da lista de encaminhamento da conta."""
    account = payload.account_email.strip().lower()
    forwarding = payload.forwarding_email.strip().lower()

    try:
        GoogleWorkspaceService.delete_forwarding_address(account, forwarding)

        log = AuditLog(
            performed_by=current_user.username,
            action="REMOVE_FORWARDING_ADDRESS",
            delegator_email=account,
            delegatee_email=forwarding,
            details=f"Endereço de encaminhamento {forwarding} removido da conta {account}.",
            status="SUCCESS"
        )
        db.add(log)
        db.commit()

        return {
            "status": "success",
            "message": f"Endereço {forwarding} removido com sucesso de {account}."
        }
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))
