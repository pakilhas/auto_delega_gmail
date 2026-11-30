import asyncio
from app.core.database import SessionLocal
from app.core.timezone import get_now_brasilia
from app.models.user import ScheduledDelegation, ScheduledDelegationStatus, AuditLog
from app.services.google_workspace import GoogleWorkspaceService

async def run_delegation_scheduler_loop():
    """
    Loop em background que:
    1. Ativa delegações e encaminhamentos recebidos do Hermes cuja data/hora de início já chegou.
    2. Revoga delegações e desativa encaminhamentos cuja data/hora de término expirou.
    """
    print("[*] Scheduler de Ativação e Revogação Automática (Hermes) iniciado...")
    while True:
        try:
            db = SessionLocal()
            now = get_now_brasilia()

            # 1. Ativar delegações e/ou encaminhamentos que atingiram o horário de início
            pending_to_start = db.query(ScheduledDelegation).filter(
                ScheduledDelegation.status == ScheduledDelegationStatus.PENDING_START,
                ScheduledDelegation.start_time <= now
            ).all()

            for item in pending_to_start:
                applied_parts = []
                errors = []
                
                # Delegação
                if getattr(item, 'enable_delegation', True):
                    try:
                        GoogleWorkspaceService.add_delegate(item.delegator_email, item.delegatee_email)
                        applied_parts.append(f"Delegação concedida para {item.delegatee_email}")
                    except Exception as err:
                        errors.append(f"Erro delegação: {str(err)}")

                # Encaminhamento
                if getattr(item, 'enable_forwarding', False):
                    fw_target = getattr(item, 'forwarding_email', None) or item.delegatee_email
                    try:
                        GoogleWorkspaceService.enable_auto_forwarding(item.delegator_email, fw_target)
                        applied_parts.append(f"Encaminhamento ativado para {fw_target}")
                    except Exception as err:
                        errors.append(f"Erro encaminhamento: {str(err)}")

                if not errors:
                    item.status = ScheduledDelegationStatus.ACTIVE
                    item.applied_at = now
                    details_str = f"Ativado automaticamente no Gmail ({item.period_reason}): " + " e ".join(applied_parts)
                    log = AuditLog(
                        performed_by="HERMES_AUTO_WORKER",
                        action="AUTO_APPLIED",
                        delegator_email=item.delegator_email,
                        delegatee_email=item.delegatee_email,
                        details=details_str,
                        status="SUCCESS"
                    )
                    db.add(log)
                    db.commit()
                    print(f"[✓] ATIVADO automaticamente: {details_str}")
                else:
                    item.status = ScheduledDelegationStatus.FAILED
                    log = AuditLog(
                        performed_by="HERMES_AUTO_WORKER",
                        action="AUTO_APPLIED",
                        delegator_email=item.delegator_email,
                        delegatee_email=item.delegatee_email,
                        details=f"Falha ao ativar automaticamente: {'; '.join(errors)}",
                        status="FAILED"
                    )
                    db.add(log)
                    db.commit()

            # 2. Revogar delegações e/ou desativar encaminhamentos que atingiram a data/hora de fim
            active_to_expire = db.query(ScheduledDelegation).filter(
                ScheduledDelegation.status == ScheduledDelegationStatus.ACTIVE,
                ScheduledDelegation.end_time <= now
            ).all()

            for item in active_to_expire:
                revoked_parts = []
                
                # Revogar delegação
                if getattr(item, 'enable_delegation', True):
                    try:
                        GoogleWorkspaceService.remove_delegate(item.delegator_email, item.delegatee_email)
                        revoked_parts.append("Delegação revogada")
                    except Exception as err:
                        err_msg = str(err)
                        print(f"[!] Falha ao revogar delegação expirada {item.id}: {err_msg}")
                        if "invalid delegate" in err_msg.lower() or "not found" in err_msg.lower() or "404" in err_msg:
                            revoked_parts.append("Delegação já inexistente")

                # Desativar encaminhamento
                if getattr(item, 'enable_forwarding', False):
                    fw_target = getattr(item, 'forwarding_email', None) or item.delegatee_email
                    try:
                        GoogleWorkspaceService.disable_auto_forwarding(item.delegator_email, remove_address=False, forwarding_email=fw_target)
                        revoked_parts.append(f"Encaminhamento para {fw_target} desativado")
                    except Exception as err:
                        print(f"[!] Falha ao desativar encaminhamento expirado {item.id}: {err}")
                        revoked_parts.append("Erro ao desativar encaminhamento")

                item.status = ScheduledDelegationStatus.EXPIRED
                item.revoked_at = now

                details_revoked = f"Finalizado automaticamente no Gmail no término do período: " + " e ".join(revoked_parts)
                log = AuditLog(
                    performed_by="HERMES_AUTO_WORKER",
                    action="AUTO_REVOKED",
                    delegator_email=item.delegator_email,
                    delegatee_email=item.delegatee_email,
                    details=details_revoked,
                    status="SUCCESS"
                )
                db.add(log)
                db.commit()
                print(f"[✓] FINALIZADO automaticamente: {details_revoked}")

            db.close()
        except Exception as e:
            print(f"[!] Erro no loop de agendamento: {e}")

        # Aguardar 60 segundos antes da próxima checagem
        await asyncio.sleep(60)
