from app.config import default_paths
from app.data_loader import load_json_list
from app.db import get_session
from app.repositories import upsert_departments

def main():
    paths = default_paths()
    departments = load_json_list(paths.departments_json)

    session = get_session()
    try:
        upsert_departments(session, departments)
        session.commit()
        print(f"Departments synced: {len(departments)}")
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()

if __name__ == "__main__":
    main()
