from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.core.config import settings

settings.validate_database()
engine = create_async_engine(
    settings.database_url.get_secret_value(),
    pool_size=4,
    max_overflow=2,
    pool_pre_ping=True,
    hide_parameters=True,
    connect_args={"connect_timeout": 12, "prepare_threshold": None},
)
Session = async_sessionmaker(engine, expire_on_commit=False)


async def database():
    async with Session.begin() as db:
        yield db
