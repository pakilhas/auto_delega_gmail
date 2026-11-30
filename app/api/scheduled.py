from typing import List, Optional
from datetime import datetime
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session
from pydantic import BaseModel
from app.core.database import get_db
from app.core.timezone import get_now_brasilia
from app.models.user import User, ScheduledDelegation, ScheduledDelegationStatus, AuditLog
from app.api.deps import get_current_user, require_operator
from app.services.google_workspace import GoogleWorkspaceService
from app.services.email_parser import EmailParserService

router = APIRouter(prefix="/api/scheduled", tags=["Delegações Agendadas & Automação"])

def parse_flexible_datetime(d_str: str) -> datetime:
    d_str = d_str.strip()
    formats = (
        "%Y-%m-%dT%H:%M",
        "%Y-%m-%dT%H:%M:%S",
        "%d/%m/%Y %H:%M",
        "%d/%m/%Y %H:%M:%S",
        "%Y-%m-%d %H:%M:%S",
        "%Y-%m-%d %H:%M",
        "%d/%m/%Y",
        "%Y-%m-%d"
    )
    for fmt in formats:
        try:
            return datetime.strptime(d_str, fmt)
        except ValueError:
            continue
    raise ValueError(f"Formato de data inválido: '{d_str}'. Use DD/MM/YYYY HH:MM ou YYYY-MM-DDTHH:MM")

class ManualScheduleCreate(BaseModel):
    delegator_email: str
    delegatee_email: str
    delegator_name: Optional[str] = None
    delegatee_name: Optional[str] = None
    period_reason: str = "Férias"
    start_time: str # "DD/MM/YYYY HH:MM" ou ISO "YYYY-MM-DDTHH:MM"
    end_time: str # "DD/MM/YYYY HH:MM" ou ISO "YYYY-MM-DDTHH:MM"
    action_type: Optional[str] = "DELEGATION" # DELEGATION, FORWARDING, BOTH
    enable_delegation: Optional[bool] = True
    enable_forwarding: Optional[bool] = False
    forwarding_email: Optional[str] = None
    notes: Optional[str] = None

class ScheduledDelegationUpdate(BaseModel):
    start_time: str
    end_time: str
    period_reason: Optional[str] = None
    action_type: Optional[str] = None
    enable_delegation: Optional[bool] = None
    enable_forwarding: Optional[bool] = None
    forwarding_email: Optional[str] = None
    notes: Optional[str] = None

@router.get("", response_model=List[dict])
def list_scheduled_delegations(
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    items = db.query(ScheduledDelegation).order_by(ScheduledDelegation.id.desc()).all()
    return [
        {
            "id": item.id,
            "delegator_name": item.delegator_name or item.delegator_email,
            "delegator_email": item.delegator_email,
            "delegatee_name": item.delegatee_name or item.delegatee_email,
            "delegatee_email": item.delegatee_email,
            "period_reason": item.period_reason or "Férias",
            "start_time": item.start_time.strftime("%d/%m/%Y %H:%M") if item.start_time else "-",
            "end_time": item.end_time.strftime("%d/%m/%Y %H:%M") if item.end_time else "-",
            "start_time_iso": item.start_time.strftime("%Y-%m-%dT%H:%M") if item.start_time else "",
            "end_time_iso": item.end_time.strftime("%Y-%m-%dT%H:%M") if item.end_time else "",
            "action_type": item.action_type or ("BOTH" if item.enable_delegation and item.enable_forwarding else ("FORWARDING" if item.enable_forwarding else "DELEGATION")),
            "enable_delegation": item.enable_delegation if item.enable_delegation is not None else True,
            "enable_forwarding": item.enable_forwarding if item.enable_forwarding is not None else False,
            "forwarding_email": item.forwarding_email or item.delegatee_email,
            "status": item.status.value,
            "notes": item.notes or "",
            "spreadsheet_url": item.spreadsheet_url,
            "applied_at": item.applied_at.strftime("%d/%m/%Y %H:%M") if item.applied_at else "-",
            "revoked_at": item.revoked_at.strftime("%d/%m/%Y %H:%M") if item.revoked_at else "-",
            "created_at": item.created_at.strftime("%d/%m/%Y %H:%M") if item.created_at else "-"
        }
        for item in items
    ]

@router.post("", response_model=dict)
def create_scheduled_delegation(
    payload: ManualScheduleCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_operator)
):
    """Cria manualmente um novo agendamento de delegação/encaminhamento com sincronização automática."""
    try:
        start_dt = parse_flexible_datetime(payload.start_time)
        end_dt = parse_flexible_datetime(payload.end_time)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))

    if start_dt >= end_dt:
        raise HTTPException(status_code=400, detail="A data de início deve ser anterior à data de término.")

    delegator_email = payload.delegator_email.strip().lower()
    delegatee_email = payload.delegatee_email.strip().lower()

    if delegator_email == delegatee_email:
        raise HTTPException(status_code=400, detail="A conta delegada e a conta de destino não podem ser iguais.")

    # Resolver tipo e ativação
    enable_delegation = payload.enable_delegation if payload.enable_delegation is not None else True
    enable_forwarding = payload.enable_forwarding if payload.enable_forwarding is not None else False
    
    if payload.action_type:
        act = payload.action_type.upper()
        if act == "FORWARDING":
            enable_forwarding = True
            if payload.enable_delegation is None:
                enable_delegation = False
        elif act in ["BOTH", "AMBOS"]:
            enable_delegation = True
            enable_forwarding = True
        elif act == "DELEGATION":
            enable_delegation = True
            if payload.enable_forwarding is None:
                enable_forwarding = False

    action_type = "BOTH" if (enable_delegation and enable_forwarding) else ("FORWARDING" if enable_forwarding else "DELEGATION")
    forwarding_email = (payload.forwarding_email or delegatee_email).strip().lower()

    now = get_now_brasilia()
    status_item = ScheduledDelegationStatus.PENDING_START
    applied_at = None

    # Se a data de início já tiver chegado ou for agora
    if start_dt <= now <= end_dt:
        has_error = False
        if enable_delegation:
            try:
                GoogleWorkspaceService.add_delegate(delegator_email, delegatee_email)
            except Exception:
                has_error = True

        if enable_forwarding:
            try:
                GoogleWorkspaceService.enable_auto_forwarding(delegator_email, forwarding_email)
            except Exception:
                has_error = True

        if not has_error:
            status_item = ScheduledDelegationStatus.ACTIVE
            applied_at = now
        else:
            status_item = ScheduledDelegationStatus.FAILED
    elif end_dt < now:
        status_item = ScheduledDelegationStatus.EXPIRED

    new_item = ScheduledDelegation(
        delegator_name=payload.delegator_name or delegator_email,
        delegator_email=delegator_email,
        delegatee_name=payload.delegatee_name or delegatee_email,
        delegatee_email=delegatee_email,
        period_reason=payload.period_reason or "Férias",
        start_time=start_dt,
        end_time=end_dt,
        action_type=action_type,
        enable_delegation=enable_delegation,
        enable_forwarding=enable_forwarding,
        forwarding_email=forwarding_email,
        notes=payload.notes,
        status=status_item,
        applied_at=applied_at,
        created_at=now
    )
    db.add(new_item)

    log = AuditLog(
        performed_by=current_user.username,
        action="SCHEDULED_CREATED",
        delegator_email=delegator_email,
        delegatee_email=delegatee_email,
        details=f"Agendamento manual criado ({payload.period_reason}). Tipo: {action_type}. Início: {start_dt.strftime('%d/%m/%Y %H:%M')}, Fim: {end_dt.strftime('%d/%m/%Y %H:%M')}. Status: {status_item.value}",
        status="SUCCESS"
    )
    db.add(log)
    db.commit()
    db.refresh(new_item)

    return {
        "status": "success",
        "message": f"Agendamento ({action_type}) criado com sucesso!",
        "id": new_item.id,
        "action_type": action_type,
        "current_status": new_item.status.value
    }

@router.put("/{item_id}", response_model=dict)
def update_scheduled_delegation(
    item_id: int,
    payload: ScheduledDelegationUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_operator)
):
    """Atualiza as datas e opções de uma delegação/encaminhamento agendado e sincroniza o Gmail em tempo real."""
    item = db.query(ScheduledDelegation).filter(ScheduledDelegation.id == item_id).first()
    if not item:
        raise HTTPException(status_code=404, detail="Agendamento não encontrado.")

    try:
        new_start_dt = parse_flexible_datetime(payload.start_time)
        new_end_dt = parse_flexible_datetime(payload.end_time)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))

    if new_start_dt >= new_end_dt:
        raise HTTPException(status_code=400, detail="A data de início deve ser anterior à data de término.")

    old_start_str = item.start_time.strftime("%d/%m/%Y %H:%M") if item.start_time else "N/A"
    old_end_str = item.end_time.strftime("%d/%m/%Y %H:%M") if item.end_time else "N/A"
    old_status = item.status

    # Atualizar opções de delegação/encaminhamento se passadas
    if payload.enable_delegation is not None:
        item.enable_delegation = payload.enable_delegation
    if payload.enable_forwarding is not None:
        item.enable_forwarding = payload.enable_forwarding
    if payload.action_type:
        item.action_type = payload.action_type
    else:
        item.action_type = "BOTH" if (item.enable_delegation and item.enable_forwarding) else ("FORWARDING" if item.enable_forwarding else "DELEGATION")
    if payload.forwarding_email:
        item.forwarding_email = payload.forwarding_email.strip().lower()

    fw_target = item.forwarding_email or item.delegatee_email

    now = get_now_brasilia()
    sync_action_message = ""

    # 1. Caso A: O novo intervalo está ativo agora (start <= now <= end)
    if new_start_dt <= now <= new_end_dt:
        if item.status != ScheduledDelegationStatus.ACTIVE:
            try:
                if item.enable_delegation:
                    GoogleWorkspaceService.add_delegate(item.delegator_email, item.delegatee_email)
                if item.enable_forwarding:
                    GoogleWorkspaceService.enable_auto_forwarding(item.delegator_email, fw_target)
                item.status = ScheduledDelegationStatus.ACTIVE
                item.applied_at = now
                sync_action_message = " e ativada imediatamente no Gmail"
            except Exception as e:
                item.status = ScheduledDelegationStatus.FAILED
                sync_action_message = f" (falha ao ativar no Gmail: {str(e)})"
        else:
            sync_action_message = " (período em vigor atualizado)"

    # 2. Caso B: O novo início foi adiado para o futuro (start > now)
    elif new_start_dt > now:
        if item.status == ScheduledDelegationStatus.ACTIVE:
            try:
                if item.enable_delegation:
                    GoogleWorkspaceService.remove_delegate(item.delegator_email, item.delegatee_email)
                if item.enable_forwarding:
                    GoogleWorkspaceService.disable_auto_forwarding(item.delegator_email, remove_address=False, forwarding_email=fw_target)
                sync_action_message = " e acessos no Gmail pausados até o novo início"
            except Exception as e:
                sync_action_message = f" (aviso ao remover acesso anterior: {str(e)})"
        item.status = ScheduledDelegationStatus.PENDING_START
        if not sync_action_message:
            sync_action_message = " (aguardando novo início programado)"

    # 3. Caso C: O novo término já passou (end < now)
    else:
        if item.status == ScheduledDelegationStatus.ACTIVE:
            try:
                if item.enable_delegation:
                    GoogleWorkspaceService.remove_delegate(item.delegator_email, item.delegatee_email)
                if item.enable_forwarding:
                    GoogleWorkspaceService.disable_auto_forwarding(item.delegator_email, remove_address=False, forwarding_email=fw_target)
                sync_action_message = " e revogada no Gmail por término atingido"
            except Exception as e:
                sync_action_message = f" (aviso ao revogar: {str(e)})"
        item.status = ScheduledDelegationStatus.EXPIRED
        item.revoked_at = now
        if not sync_action_message:
            sync_action_message = " (marcada como expirada)"

    # Atualizar campos
    item.start_time = new_start_dt
    item.end_time = new_end_dt
    if payload.period_reason:
        item.period_reason = payload.period_reason
    if payload.notes is not None:
        item.notes = payload.notes

    # Registrar Log de Auditoria
    log = AuditLog(
        performed_by=current_user.username,
        action="SCHEDULED_UPDATED",
        delegator_email=item.delegator_email,
        delegatee_email=item.delegatee_email,
        details=(
            f"Alterado manualmente ({item.action_type}). "
            f"Início: {old_start_str} -> {new_start_dt.strftime('%d/%m/%Y %H:%M')}, "
            f"Fim: {old_end_str} -> {new_end_dt.strftime('%d/%m/%Y %H:%M')}. "
            f"Status: {old_status.value} -> {item.status.value}{sync_action_message}."
        ),
        status="SUCCESS"
    )
    db.add(log)
    db.commit()
    db.refresh(item)

    return {
        "status": "success",
        "message": f"Agendamento atualizado com sucesso{sync_action_message}!",
        "id": item.id,
        "new_status": item.status.value,
        "action_type": item.action_type,
        "start_time": item.start_time.strftime("%d/%m/%Y %H:%M"),
        "end_time": item.end_time.strftime("%d/%m/%Y %H:%M")
    }

@router.delete("/{item_id}")
def delete_scheduled_delegation(
    item_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_operator)
):
    """Exclui um agendamento e remove a delegação/encaminhamento no Gmail se estiver ativa."""
    item = db.query(ScheduledDelegation).filter(ScheduledDelegation.id == item_id).first()
    if not item:
        raise HTTPException(status_code=404, detail="Agendamento não encontrado.")

    if item.status == ScheduledDelegationStatus.ACTIVE:
        if getattr(item, 'enable_delegation', True):
            try:
                GoogleWorkspaceService.remove_delegate(item.delegator_email, item.delegatee_email)
            except Exception as e:
                print(f"[!] Erro ao remover delegação do Gmail durante exclusão: {e}")
        if getattr(item, 'enable_forwarding', False):
            try:
                fw_target = item.forwarding_email or item.delegatee_email
                GoogleWorkspaceService.disable_auto_forwarding(item.delegator_email, remove_address=False, forwarding_email=fw_target)
            except Exception as e:
                print(f"[!] Erro ao desativar encaminhamento durante exclusão: {e}")

    log = AuditLog(
        performed_by=current_user.username,
        action="SCHEDULED_DELETED",
        delegator_email=item.delegator_email,
        delegatee_email=item.delegatee_email,
        details=f"Agendamento #{item.id} ({item.period_reason} - {item.action_type}) excluído por {current_user.username}.",
        status="SUCCESS"
    )
    db.add(log)
    db.delete(item)
    db.commit()

    return {"status": "success", "message": "Agendamento excluído com sucesso!"}

@router.post("/trigger-email-check")
def trigger_email_check(
    db: Session = Depends(get_db),
    current_user: User = Depends(require_operator)
):
    """Força uma verificação imediata de novos e-mails de delegação/encaminhamento na caixa suporte."""
    new_requests = EmailParserService.read_unread_delegation_emails()
    count = 0
    now = get_now_brasilia()

    for req in new_requests:
        existing = db.query(ScheduledDelegation).filter(
            ScheduledDelegation.source_message_id == req['message_id']
        ).first()

        if not existing:
            action_type = req.get('action_type', 'DELEGATION')
            enable_delegation = req.get('enable_delegation', True)
            enable_forwarding = req.get('enable_forwarding', False)
            forwarding_email = req.get('delegatee_email')

            new_item = ScheduledDelegation(
                source_message_id=req['message_id'],
                delegator_name=req.get('delegator_name'),
                delegator_email=req['delegator_email'],
                delegatee_name=req.get('delegatee_name'),
                delegatee_email=req['delegatee_email'],
                period_reason=req.get('period_reason', 'Férias'),
                start_time=req['start_time'],
                end_time=req['end_time'],
                spreadsheet_url=req.get('spreadsheet_url'),
                action_type=action_type,
                enable_delegation=enable_delegation,
                enable_forwarding=enable_forwarding,
                forwarding_email=forwarding_email,
                status=ScheduledDelegationStatus.PENDING_START,
                created_at=now
            )
            # Se o início já passou ou é agora, ativa imediatamente
            if new_item.start_time <= now <= new_item.end_time:
                has_error = False
                if enable_delegation:
                    try:
                        GoogleWorkspaceService.add_delegate(new_item.delegator_email, new_item.delegatee_email)
                    except Exception:
                        has_error = True
                if enable_forwarding:
                    try:
                        GoogleWorkspaceService.enable_auto_forwarding(new_item.delegator_email, forwarding_email)
                    except Exception:
                        has_error = True

                if not has_error:
                    new_item.status = ScheduledDelegationStatus.ACTIVE
                    new_item.applied_at = now
                else:
                    new_item.status = ScheduledDelegationStatus.FAILED

            db.add(new_item)
            count += 1

    db.commit()
    return {"status": "success", "message": f"{count} novas solicitações importadas do e-mail!"}

@router.post("/{item_id}/apply-now")
def apply_scheduled_now(
    item_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_operator)
):
    item = db.query(ScheduledDelegation).filter(ScheduledDelegation.id == item_id).first()
    if not item:
        raise HTTPException(status_code=404, detail="Agendamento não encontrado.")

    now = get_now_brasilia()
    applied_parts = []
    try:
        if getattr(item, 'enable_delegation', True):
            GoogleWorkspaceService.add_delegate(item.delegator_email, item.delegatee_email)
            applied_parts.append("Delegação")
        if getattr(item, 'enable_forwarding', False):
            fw_target = item.forwarding_email or item.delegatee_email
            GoogleWorkspaceService.enable_auto_forwarding(item.delegator_email, fw_target)
            applied_parts.append(f"Encaminhamento para {fw_target}")

        item.status = ScheduledDelegationStatus.ACTIVE
        item.applied_at = now
        
        log = AuditLog(
            performed_by=current_user.username,
            action="MANUAL_TRIGGER_APPLIED",
            delegator_email=item.delegator_email,
            delegatee_email=item.delegatee_email,
            details=f"Ativação manual antes do prazo: " + " + ".join(applied_parts),
            status="SUCCESS"
        )
        db.add(log)
        db.commit()
        return {"status": "success", "message": f"Ativação manual realizada com sucesso no Gmail! ({' + '.join(applied_parts)})"}
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))

@router.post("/{item_id}/revoke-now")
def revoke_scheduled_now(
    item_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_operator)
):
    item = db.query(ScheduledDelegation).filter(ScheduledDelegation.id == item_id).first()
    if not item:
        raise HTTPException(status_code=404, detail="Agendamento não encontrado.")

    now = get_now_brasilia()
    revoked_parts = []
    try:
        if getattr(item, 'enable_delegation', True):
            GoogleWorkspaceService.remove_delegate(item.delegator_email, item.delegatee_email)
            revoked_parts.append("Delegação")
        if getattr(item, 'enable_forwarding', False):
            fw_target = item.forwarding_email or item.delegatee_email
            GoogleWorkspaceService.disable_auto_forwarding(item.delegator_email, remove_address=False, forwarding_email=fw_target)
            revoked_parts.append(f"Encaminhamento ({fw_target})")

        item.status = ScheduledDelegationStatus.EXPIRED
        item.revoked_at = now

        log = AuditLog(
            performed_by=current_user.username,
            action="MANUAL_TRIGGER_REVOKED",
            delegator_email=item.delegator_email,
            delegatee_email=item.delegatee_email,
            details=f"Revogação manual: " + " + ".join(revoked_parts),
            status="SUCCESS"
        )
        db.add(log)
        db.commit()
        return {"status": "success", "message": f"Revogação concluída com sucesso no Gmail! ({' + '.join(revoked_parts)})"}
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))
