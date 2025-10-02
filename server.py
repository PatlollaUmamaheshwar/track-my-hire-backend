from fastapi import FastAPI, APIRouter, HTTPException, Depends, BackgroundTasks, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from sqlalchemy.orm import Session
from sqlalchemy import select, and_, desc, func
from sqlalchemy.ext.asyncio import AsyncSession
from datetime import datetime, timezone, timedelta
from typing import List, Optional, Dict, Any
from pydantic import BaseModel, Field
import os
import uuid
import json
import asyncio
from contextlib import asynccontextmanager

# Import our modules
from database import get_db, init_db, async_session
from models_simple import (
    Application, ApplicationEvent, StageSnapshot, ReasonRecord, CoachCard, Tenant,
    ApplicationStage, EventIntent, ReasonSource,
    ApplicationCreate, ApplicationResponse, EventResponse, CoachCardResponse
)
from ai.llm_client import AIClient
from services.scoring import job_scorer

# Security
security = HTTPBearer()

app = FastAPI(
    title="Track My Hire API",
    description="Multi-channel job application tracking with AI-powered insights",
    version="1.0.0"
)

# Initialize database on startup
@app.on_event("startup")
async def startup_event():
    await init_db()

# CORS middleware
app.add_middleware(
    CORSMiddleware,
    allow_origins=os.environ.get('CORS_ORIGINS', '*').split(','),
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# API Router with /api prefix
api_router = APIRouter(prefix="/api")

# Pydantic Models
class TenantCreate(BaseModel):
    name: str
    email: str

class TenantResponse(BaseModel):
    id: str
    name: str
    email: str
    created_at: datetime
    is_active: bool
    
    class Config:
        from_attributes = True

class EventCreate(BaseModel):
    application_id: str
    source: str = Field(..., description="email, portal, calendar, manual")
    event_type: str
    subject: Optional[str] = None
    body: Optional[str] = None
    sender: Optional[str] = None
    raw_payload: Optional[Dict[str, Any]] = None

class DFORequest(BaseModel):
    application_id: str
    reason_codes: List[str] = Field(..., max_items=12)
    free_text_feedback: Optional[str] = Field(None, max_length=280)

class ScoreRequest(BaseModel):
    candidate_profile: Dict[str, Any]
    job_description: Dict[str, Any]
    application_data: Optional[Dict[str, Any]] = None

class EmailDraftRequest(BaseModel):
    context: Dict[str, Any]
    email_type: str = Field(..., description="check_in, thank_you, scheduling_reply, offer_question")
    tone: str = Field(default="neutral", description="neutral, warm, concise")

class InterviewPrepRequest(BaseModel):
    job_description: str
    stage: ApplicationStage
    candidate_profile: Optional[Dict[str, Any]] = None

# Helper function to get current tenant (simplified - in production use JWT)
async def get_current_tenant(credentials: HTTPAuthorizationCredentials = Depends(security)) -> str:
    # For MVP, return a default tenant ID - create if not exists
    default_tenant_id = "550e8400-e29b-41d4-a716-446655440000"
    
    # Check if default tenant exists, create if not
    async with async_session() as db:
        query = select(Tenant).where(Tenant.id == uuid.UUID(default_tenant_id))
        result = await db.execute(query)
        tenant = result.scalar_one_or_none()
        
        if not tenant:
            tenant = Tenant(
                id=uuid.UUID(default_tenant_id),
                name="Default User",
                email="user@trackmyhire.com"
            )
            db.add(tenant)
            await db.commit()
    
    return default_tenant_id

# === TENANT MANAGEMENT ===
@api_router.post("/tenants", response_model=TenantResponse)
async def create_tenant(tenant_data: TenantCreate, db: AsyncSession = Depends(get_db)):
    """Create a new tenant"""
    tenant = Tenant(
        name=tenant_data.name,
        email=tenant_data.email
    )
    db.add(tenant)
    await db.commit()
    await db.refresh(tenant)
    
    return TenantResponse(
        id=str(tenant.id),
        name=tenant.name,
        email=tenant.email,
        created_at=tenant.created_at,
        is_active=tenant.is_active
    )

# === APPLICATION MANAGEMENT ===
@api_router.post("/applications", response_model=ApplicationResponse)
async def create_application(
    app_data: ApplicationCreate,
    db: AsyncSession = Depends(get_db),
    tenant_id: str = Depends(get_current_tenant)
):
    """Create a new job application"""
    application = Application(
        tenant_id=uuid.UUID(tenant_id),
        **app_data.dict()
    )
    
    db.add(application)
    await db.commit()
    await db.refresh(application)
    
    # Create initial stage snapshot
    initial_snapshot = StageSnapshot(
        application_id=application.id,
        tenant_id=application.tenant_id,
        stage=ApplicationStage.DRAFT
    )
    db.add(initial_snapshot)
    await db.commit()
    
    return ApplicationResponse.from_orm(application)

@api_router.get("/applications", response_model=List[ApplicationResponse])
async def get_applications(
    db: AsyncSession = Depends(get_db),
    tenant_id: str = Depends(get_current_tenant),
    stage: Optional[ApplicationStage] = None,
    limit: int = 50
):
    """Get applications for current tenant"""
    query = select(Application).where(
        and_(
            Application.tenant_id == uuid.UUID(tenant_id),
            Application.is_active == True
        )
    )
    
    if stage:
        query = query.where(Application.current_stage == stage)
    
    query = query.order_by(desc(Application.last_activity)).limit(limit)
    
    result = await db.execute(query)
    applications = result.scalars().all()
    
    return [ApplicationResponse.from_orm(app) for app in applications]

@api_router.get("/applications/{application_id}", response_model=ApplicationResponse)
async def get_application(
    application_id: str,
    db: AsyncSession = Depends(get_db),
    tenant_id: str = Depends(get_current_tenant)
):
    """Get specific application"""
    query = select(Application).where(
        and_(
            Application.id == uuid.UUID(application_id),
            Application.tenant_id == uuid.UUID(tenant_id)
        )
    )
    
    result = await db.execute(query)
    application = result.scalar_one_or_none()
    
    if not application:
        raise HTTPException(status_code=404, detail="Application not found")
    
    return ApplicationResponse.from_orm(application)

# === EVENT INGESTION & PROCESSING ===
@api_router.post("/events", response_model=EventResponse)
async def create_event(
    event_data: EventCreate,
    background_tasks: BackgroundTasks,
    db: AsyncSession = Depends(get_db),
    tenant_id: str = Depends(get_current_tenant)
):
    """Ingest a new event and process it"""
    
    # Verify application belongs to tenant
    app_query = select(Application).where(
        and_(
            Application.id == uuid.UUID(event_data.application_id),
            Application.tenant_id == uuid.UUID(tenant_id)
        )
    )
    app_result = await db.execute(app_query)
    application = app_result.scalar_one_or_none()
    
    if not application:
        raise HTTPException(status_code=404, detail="Application not found")
    
    # Create event
    event = ApplicationEvent(
        application_id=uuid.UUID(event_data.application_id),
        tenant_id=uuid.UUID(tenant_id),
        source=event_data.source,
        event_type=event_data.event_type,
        subject=event_data.subject,
        body=event_data.body,
        sender=event_data.sender,
        raw_payload=event_data.raw_payload,
        stage_before=application.current_stage
    )
    
    db.add(event)
    await db.commit()
    await db.refresh(event)
    
    # Process event in background
    background_tasks.add_task(process_event, str(event.id), tenant_id)
    
    return EventResponse.from_orm(event)

async def process_event(event_id: str, tenant_id: str):
    """Background task to process event with AI"""
    async with async_session() as db:
        # Get event
        query = select(ApplicationEvent).where(ApplicationEvent.id == uuid.UUID(event_id))
        result = await db.execute(query)
        event = result.scalar_one_or_none()
        
        if not event:
            return
        
        # Get application
        app_query = select(Application).where(Application.id == event.application_id)
        app_result = await db.execute(app_query)
        application = app_result.scalar_one_or_none()
        
        if not application:
            return
        
        # Classify intent using AI
        intent_result = await ai_client.classify_intent(
            subject=event.subject or "",
            body=event.body or "",
            sender=event.sender or ""
        )
        
        event.intent = EventIntent(intent_result.get("intent", "none"))
        event.intent_confidence = intent_result.get("confidence", 0.0)
        
        # Stage transition logic
        new_stage = None
        if event.intent == EventIntent.REJECTION and event.intent_confidence >= 0.6:
            new_stage = ApplicationStage.CLOSED
        elif event.intent == EventIntent.OFFER and event.intent_confidence >= 0.6:
            new_stage = ApplicationStage.OFFER
        elif event.intent == EventIntent.INVITE and event.intent_confidence >= 0.6:
            if application.current_stage == ApplicationStage.APPLIED:
                new_stage = ApplicationStage.RECRUITER
            elif application.current_stage == ApplicationStage.RECRUITER:
                new_stage = ApplicationStage.HIRING_MANAGER
        elif event.intent == EventIntent.SCHEDULE and event.intent_confidence >= 0.6:
            if application.current_stage in [ApplicationStage.RECRUITER, ApplicationStage.HIRING_MANAGER]:
                new_stage = ApplicationStage.PANEL
        
        # Update application stage if changed
        if new_stage and new_stage != application.current_stage:
            event.stage_after = new_stage
            application.current_stage = new_stage
            application.last_activity = datetime.now(timezone.utc)
            
            # Create stage snapshot
            snapshot = StageSnapshot(
                application_id=application.id,
                tenant_id=application.tenant_id,
                stage=new_stage,
                trigger_event_id=event.id
            )
            db.add(snapshot)
        
        await db.commit()

@api_router.get("/applications/{application_id}/events", response_model=List[EventResponse])
async def get_application_events(
    application_id: str,
    db: AsyncSession = Depends(get_db),
    tenant_id: str = Depends(get_current_tenant)
):
    """Get events for an application"""
    query = select(ApplicationEvent).where(
        and_(
            ApplicationEvent.application_id == uuid.UUID(application_id),
            ApplicationEvent.tenant_id == uuid.UUID(tenant_id)
        )
    ).order_by(desc(ApplicationEvent.processed_at))
    
    result = await db.execute(query)
    events = result.scalars().all()
    
    return [EventResponse.from_orm(event) for event in events]

# === JOB MATCH SCORING ===
@api_router.post("/applications/{application_id}/score")
async def calculate_job_match_score(
    application_id: str,
    score_request: ScoreRequest,
    db: AsyncSession = Depends(get_db),
    tenant_id: str = Depends(get_current_tenant)
):
    """Calculate explainable job match score"""
    
    # Verify application belongs to tenant
    app_query = select(Application).where(
        and_(
            Application.id == uuid.UUID(application_id),
            Application.tenant_id == uuid.UUID(tenant_id)
        )
    )
    app_result = await db.execute(app_query)
    application = app_result.scalar_one_or_none()
    
    if not application:
        raise HTTPException(status_code=404, detail="Application not found")
    
    # Calculate score
    score, explanation = job_scorer.calculate_score(
        score_request.candidate_profile,
        score_request.job_description,
        score_request.application_data
    )
    
    # Update application
    application.job_match_score = score
    application.score_explanation = explanation
    await db.commit()
    
    return explanation

# === DECISION FEEDBACK ORCHESTRATOR (DFO) ===
@api_router.post("/applications/{application_id}/feedback")
async def submit_rejection_feedback(
    application_id: str,
    feedback: DFORequest,
    background_tasks: BackgroundTasks,
    db: AsyncSession = Depends(get_db),
    tenant_id: str = Depends(get_current_tenant)
):
    """Submit structured rejection feedback"""
    
    # Verify application
    app_query = select(Application).where(
        and_(
            Application.id == uuid.UUID(application_id),
            Application.tenant_id == uuid.UUID(tenant_id)
        )
    )
    app_result = await db.execute(app_query)
    application = app_result.scalar_one_or_none()
    
    if not application:
        raise HTTPException(status_code=404, detail="Application not found")
    
    # Moderate free text feedback
    moderated_text = feedback.free_text_feedback
    if feedback.free_text_feedback:
        moderation_result = await ai_client.moderate_content(feedback.free_text_feedback)
        if not moderation_result.get("is_safe", True):
            moderated_text = moderation_result.get("sanitized_text", feedback.free_text_feedback)
    
    # Create reason records
    reason_records = []
    for reason_code in feedback.reason_codes:
        reason_record = ReasonRecord(
            application_id=uuid.UUID(application_id),
            tenant_id=uuid.UUID(tenant_id),
            reason_code=reason_code,
            source=ReasonSource.EXPLICIT,
            free_text_feedback=moderated_text,
            expires_at=datetime.now(timezone.utc) + timedelta(days=365)  # 12 months retention
        )
        db.add(reason_record)
        reason_records.append(reason_record)
    
    await db.commit()
    
    # Generate coach cards in background
    for reason_record in reason_records:
        background_tasks.add_task(
            generate_coach_cards,
            str(reason_record.id),
            tenant_id
        )
    
    return {"message": "Feedback submitted successfully", "reason_count": len(feedback.reason_codes)}

async def generate_coach_cards(reason_record_id: str, tenant_id: str):
    """Background task to generate AI-powered coach cards"""
    async with async_session() as db:
        # Get reason record
        query = select(ReasonRecord).where(ReasonRecord.id == uuid.UUID(reason_record_id))
        result = await db.execute(query)
        reason_record = result.scalar_one_or_none()
        
        if not reason_record:
            return
        
        # Get application for context
        app_query = select(Application).where(Application.id == reason_record.application_id)
        app_result = await db.execute(app_query)
        application = app_result.scalar_one_or_none()
        
        if not application:
            return
        
        # Generate coach cards using AI
        candidate_profile = {
            "current_role": "Software Engineer",  # In production, get from user profile
            "skills": [],
            "experience_years": 3
        }
        
        coach_cards_result = await ai_client.generate_coach_cards(
            reason_record.reason_code,
            candidate_profile,
            application.job_description or ""
        )
        
        # Create coach cards
        for card_data in coach_cards_result.get("cards", []):
            coach_card = CoachCard(
                reason_record_id=reason_record.id,
                tenant_id=reason_record.tenant_id,
                title=card_data.get("title", "Improvement Action"),
                duration_minutes=card_data.get("duration_min", 20),
                actions=card_data.get("actions", []),
                resources=card_data.get("resources", [])
            )
            db.add(coach_card)
        
        await db.commit()

@api_router.post("/applications/{application_id}/infer-reasons")
async def infer_rejection_reasons(
    application_id: str,
    background_tasks: BackgroundTasks,
    db: AsyncSession = Depends(get_db),
    tenant_id: str = Depends(get_current_tenant)
):
    """Infer rejection reasons using AI when no explicit feedback provided"""
    
    # Verify application
    app_query = select(Application).where(
        and_(
            Application.id == uuid.UUID(application_id),
            Application.tenant_id == uuid.UUID(tenant_id)
        )
    )
    app_result = await db.execute(app_query)
    application = app_result.scalar_one_or_none()
    
    if not application:
        raise HTTPException(status_code=404, detail="Application not found")
    
    # Get stage progression
    stage_query = select(StageSnapshot).where(
        StageSnapshot.application_id == uuid.UUID(application_id)
    ).order_by(StageSnapshot.entered_at)
    stage_result = await db.execute(stage_query)
    stages = stage_result.scalars().all()
    stage_path = [stage.stage.value for stage in stages]
    
    # Infer reasons using AI
    reasons_result = await ai_client.infer_rejection_reasons(
        resume_jd_similarity=0.7,  # In production, calculate actual similarity
        stage_path=stage_path,
        assessment_score=None,
        communication_latency_hours=48,
        other_signals={}
    )
    
    # Create inferred reason records
    for reason_data in reasons_result.get("reasons", []):
        reason_record = ReasonRecord(
            application_id=uuid.UUID(application_id),
            tenant_id=uuid.UUID(tenant_id),
            reason_code=reason_data.get("code"),
            confidence=reason_data.get("confidence", 0.5),
            source=ReasonSource.INFERRED,
            evidence=reason_data.get("evidence", []),
            expires_at=datetime.now(timezone.utc) + timedelta(days=365)
        )
        db.add(reason_record)
        
        await db.commit()
        
        # Generate coach cards
        background_tasks.add_task(
            generate_coach_cards,
            str(reason_record.id),
            tenant_id
        )
    
    return reasons_result

# === COACH CARDS ===
@api_router.get("/applications/{application_id}/coach-cards", response_model=List[CoachCardResponse])
async def get_coach_cards(
    application_id: str,
    db: AsyncSession = Depends(get_db),
    tenant_id: str = Depends(get_current_tenant)
):
    """Get coach cards for an application"""
    query = select(CoachCard).join(ReasonRecord).where(
        and_(
            ReasonRecord.application_id == uuid.UUID(application_id),
            ReasonRecord.tenant_id == uuid.UUID(tenant_id)
        )
    ).order_by(CoachCard.priority, desc(CoachCard.created_at))
    
    result = await db.execute(query)
    coach_cards = result.scalars().all()
    
    return [CoachCardResponse.from_orm(card) for card in coach_cards]

@api_router.patch("/coach-cards/{card_id}/complete")
async def mark_coach_card_complete(
    card_id: str,
    db: AsyncSession = Depends(get_db),
    tenant_id: str = Depends(get_current_tenant)
):
    """Mark a coach card as completed"""
    query = select(CoachCard).where(
        and_(
            CoachCard.id == uuid.UUID(card_id),
            CoachCard.tenant_id == uuid.UUID(tenant_id)
        )
    )
    
    result = await db.execute(query)
    card = result.scalar_one_or_none()
    
    if not card:
        raise HTTPException(status_code=404, detail="Coach card not found")
    
    card.completed_at = datetime.now(timezone.utc)
    await db.commit()
    
    return {"message": "Coach card marked as complete"}

# === AI-POWERED EMAIL DRAFTING ===
@api_router.post("/draft-email")
async def draft_email(
    request: EmailDraftRequest,
    tenant_id: str = Depends(get_current_tenant)
):
    """Draft professional emails using AI"""
    
    email_content = await ai_client.draft_email(
        context=request.context,
        email_type=request.email_type,
        tone=request.tone
    )
    
    return {
        "email_content": email_content,
        "type": request.email_type,
        "tone": request.tone
    }

# === INTERVIEW PREPARATION ===
@api_router.post("/interview-prep")
async def generate_interview_prep(
    request: InterviewPrepRequest,
    tenant_id: str = Depends(get_current_tenant)
):
    """Generate interview preparation questions and talking points"""
    
    # Use AI to generate questions based on job description and stage
    prep_prompt = f"""
    Generate interview preparation for {request.stage.value} stage:
    
    Job Description: {request.job_description}
    
    Provide 5-7 likely questions and 3 talking points for each.
    Include STAR method examples for behavioral questions.
    """
    
    # For MVP, return structured sample data
    # In production, use AI client to generate personalized content
    
    questions = [
        {
            "question": "Tell me about your experience with [relevant technology]",
            "type": "technical",
            "talking_points": [
                "Specific project where you used this technology",
                "Challenges you overcame and solutions you implemented", 
                "Results and impact of your work"
            ]
        },
        {
            "question": "Describe a time when you had to work under tight deadlines",
            "type": "behavioral",
            "talking_points": [
                "Situation: Clear context and timeline pressures",
                "Task: Your specific responsibilities and goals",
                "Action: Concrete steps you took to manage time and deliver",
                "Result: Successful outcome and lessons learned"
            ]
        },
        {
            "question": "Why are you interested in this role and our company?",
            "type": "motivation",
            "talking_points": [
                "Specific aspects of the role that align with your career goals",
                "Company values or mission that resonate with you",
                "How your skills and experience can contribute to their success"
            ]
        }
    ]
    
    return {
        "stage": request.stage.value,
        "questions": questions,
        "general_tips": [
            "Research the company's recent news and developments",
            "Prepare specific examples that demonstrate your problem-solving skills",
            "Practice explaining technical concepts in simple terms",
            "Prepare thoughtful questions about the role and team dynamics"
        ]
    }

# === DASHBOARD & ANALYTICS ===
@api_router.get("/dashboard")
async def get_dashboard_data(
    db: AsyncSession = Depends(get_db),
    tenant_id: str = Depends(get_current_tenant)
):
    """Get dashboard overview data"""
    
    # Application counts by stage
    stage_counts = {}
    for stage in ApplicationStage:
        count_query = select(func.count(Application.id)).where(
            and_(
                Application.tenant_id == uuid.UUID(tenant_id),
                Application.current_stage == stage,
                Application.is_active == True
            )
        )
        result = await db.execute(count_query)
        stage_counts[stage.value] = result.scalar()
    
    # Recent activity
    recent_query = select(Application).where(
        and_(
            Application.tenant_id == uuid.UUID(tenant_id),
            Application.is_active == True
        )
    ).order_by(desc(Application.last_activity)).limit(5)
    
    recent_result = await db.execute(recent_query)
    recent_apps = recent_result.scalars().all()
    
    # Score distribution
    high_score_query = select(func.count(Application.id)).where(
        and_(
            Application.tenant_id == uuid.UUID(tenant_id),
            Application.job_match_score >= 65,
            Application.is_active == True
        )
    )
    high_score_result = await db.execute(high_score_query)
    high_score_count = high_score_result.scalar()
    
    return {
        "stage_counts": stage_counts,
        "recent_applications": [ApplicationResponse.from_orm(app) for app in recent_apps],
        "high_score_applications": high_score_count,
        "total_applications": sum(stage_counts.values())
    }

# Basic routes
@api_router.get("/")
async def root():
    return {"message": "Track My Hire API v1.0.0", "status": "operational"}

@api_router.get("/health")
async def health_check():
    return {"status": "healthy", "timestamp": datetime.now(timezone.utc)}

# Include the router
app.include_router(api_router)

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8001)
