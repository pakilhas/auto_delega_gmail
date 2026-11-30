import os
from sqlalchemy import create_engine
from sqlalchemy.ext.declarative import declarative_base
from sqlalchemy.orm import sessionmaker
from app.core.config import settings

# Resolve URL do banco com suporte a container Docker e host Windows
db_url = settings.DATABASE_URL
if db_url.startswith("sqlite:////app/data/") and not os.path.exists("/app"):
    base_dir = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    local_db_path = os.path.join(base_dir, "data", "delega_atl.db")
    db_url = f"sqlite:///{local_db_path}"

# Garante que o diretório de dados exista
if db_url.startswith("sqlite:///"):
    db_path = db_url.replace("sqlite:///", "")
    db_dir = os.path.dirname(db_path)
    if db_dir and not os.path.exists(db_dir):
        try:
            os.makedirs(db_dir, exist_ok=True)
        except Exception:
            pass

engine = create_engine(
    db_url,
    connect_args={"check_same_thread": False} if db_url.startswith("sqlite") else {}
)

SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
Base = declarative_base()

def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()

def check_and_migrate_db():
    """Garante que novas colunas adicionadas ao modelo existam no banco SQLite."""
    from sqlalchemy import text
    try:
        with engine.connect() as conn:
            # Verificar se a tabela scheduled_delegations existe
            table_check = conn.execute(text("SELECT name FROM sqlite_master WHERE type='table' AND name='scheduled_delegations';")).fetchone()
            if not table_check:
                return

            result = conn.execute(text("PRAGMA table_info(scheduled_delegations)"))
            columns = [row[1] for row in result.fetchall()]

            if "action_type" not in columns:
                conn.execute(text("ALTER TABLE scheduled_delegations ADD COLUMN action_type VARCHAR(50) DEFAULT 'DELEGATION';"))
                print("[*] Migração: Coluna 'action_type' adicionada em scheduled_delegations.")
            if "enable_delegation" not in columns:
                conn.execute(text("ALTER TABLE scheduled_delegations ADD COLUMN enable_delegation BOOLEAN DEFAULT 1;"))
                print("[*] Migração: Coluna 'enable_delegation' adicionada em scheduled_delegations.")
            if "enable_forwarding" not in columns:
                conn.execute(text("ALTER TABLE scheduled_delegations ADD COLUMN enable_forwarding BOOLEAN DEFAULT 0;"))
                print("[*] Migração: Coluna 'enable_forwarding' adicionada em scheduled_delegations.")
            if "forwarding_email" not in columns:
                conn.execute(text("ALTER TABLE scheduled_delegations ADD COLUMN forwarding_email VARCHAR(100);"))
                print("[*] Migração: Coluna 'forwarding_email' adicionada em scheduled_delegations.")
            conn.commit()
    except Exception as e:
        print(f"[!] Aviso na migração de banco de dados: {e}")
