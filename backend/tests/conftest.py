import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app import models  # noqa: F401
from app.core.config import settings
from app.db.session import Base, get_db
from app.main import create_app
from app.models.user import User
from app.services.auth import create_access_token, hash_password
from app.services.broker import InMemoryBroker
from app.services.cache import InMemoryCache, get_cache


@pytest.fixture(autouse=True)
def _test_settings():
    settings.jwt_secret_key = "test-jwt-secret-key-that-is-long-enough-32-bytes"
    settings.token_xor_key = "test-xor-key"
    settings.cors_origins = "http://localhost:5173,http://127.0.0.1:5173,http://testserver"
    settings.daily_note_limit = 1000
    settings.daily_note_global_limit = 10000
    settings.daily_ai_limit = 1000
    settings.daily_ai_global_limit = 10000
    settings.daily_reindex_limit = 1000
    settings.daily_reindex_global_limit = 10000
    settings.daily_transcribe_limit = 1000
    settings.daily_transcribe_global_limit = 10000
    settings.daily_email_limit = 1000
    settings.daily_email_global_limit = 10000
    settings.auth_register_limit = 1000
    settings.auth_login_limit = 1000
    settings.auth_verify_limit = 1000
    settings.auth_resend_limit = 1000
    settings.auth_forgot_limit = 1000
    settings.auth_reset_limit = 1000
    settings.auth_refresh_limit = 1000
    settings.general_rate_limit = 1000
    settings.general_rate_window_seconds = 60
    settings.trust_proxy_headers = False
    settings.brevo_api_key = ""
    settings.brevo_sender_email = ""
    yield


@pytest.fixture()
def db_session():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
        future=True,
    )
    Base.metadata.create_all(engine)
    TestingSessionLocal = sessionmaker(
        bind=engine,
        autoflush=False,
        autocommit=False,
        future=True,
    )
    db = TestingSessionLocal()
    try:
        yield db
    finally:
        db.close()
        Base.metadata.drop_all(engine)
        engine.dispose()


@pytest.fixture()
def cache():
    return InMemoryCache()


@pytest.fixture()
def broker():
    return InMemoryBroker()


@pytest.fixture()
def client(db_session, cache):
    app = create_app()

    def override_get_db():
        yield db_session

    def override_get_cache():
        return cache

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[get_cache] = override_get_cache
    app.state.cache = cache
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()


@pytest.fixture()
def user(db_session):
    u = User(email="test@example.com", password_hash=hash_password("password123"), is_email_verified=True)
    db_session.add(u)
    db_session.commit()
    db_session.refresh(u)
    return u


@pytest.fixture()
def auth_client(client, user):
    token = create_access_token(user.id)
    client.cookies.set(settings.auth_cookie_name, token)
    return client


@pytest.fixture()
def other_user(db_session):
    u = User(email="other@example.com", password_hash=hash_password("password123"), is_email_verified=True)
    db_session.add(u)
    db_session.commit()
    db_session.refresh(u)
    return u


@pytest.fixture()
def other_auth_client(client, other_user):
    # returns a separate TestClient-like context by setting cookie value swapped per-request in tests
    return other_user
