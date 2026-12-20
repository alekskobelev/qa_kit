from common.db import create_db_engine, get_database_url, make_session_factory

DATABASE_URL = get_database_url()
engine = create_db_engine(DATABASE_URL)
SessionLocal = make_session_factory(engine)
