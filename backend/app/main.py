from fastapi import FastAPI
from pydantic import BaseModel

app = FastAPI(title="CRM Schmid API")


class HealthOut(BaseModel):
    status: str


@app.get("/health", response_model=HealthOut)
async def health() -> HealthOut:
    return HealthOut(status="ok")
