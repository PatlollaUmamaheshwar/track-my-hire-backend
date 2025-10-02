from sqlalchemy import Column, String, DateTime, Integer, Text, Float, JSON, Boolean, ForeignKey, Enum as SQLEnum
from sqlalchemy.orm import relationship
from sqlalchemy.ext.declarative import declarative_base
from sqlalchemy.dialects.postgresql import UUID
from datetime import datetime, timezone
import uuid
import enum
from pydantic import BaseModel, Field
from typing import List, Optional, Dict, Any

Base = declarative_base()

# Enums
class ApplicationStage(str, enum.Enum):
    DRAFT = "draft"
    APPLIED = "applied"
    RECRUITER = "recruiter"
    HIRING_MANAGER = "hiring_manager"
    PANEL = "panel"
    OFFER = "offer"
    CLOSED = "closed"

class EventIntent(str, enum.Enum):
    INVITE = "invite"
    SCHEDULE = "schedule"
    STATUS_UPDATE = "status_update"
    REJECTION = "rejection"
    OFFER = "offer"
    NONE = "none"

class ReasonSource(str, enum.Enum):
    EXPLICIT = "explicit"
    EXTRACTED = "extracted"
    INFERRED = "inferred"

# Simplified Database Models
class Tenant(Base):
    __tablename__ = "tenants"
    
    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    name = Column(String(255), nullable=False)
    email = Column(String(255), unique=True, nullable=False)
    encrypted_credentials = Column(JSON)
    created_at = Column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))
    updated_at = Column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), onupdate=lambda: datetime.now(timezone.utc))
    is_active = Column(Boolean, default=True)

class Application(Base):
    __tablename__ = "applications"
    
    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tenant_id = Column(UUID(as_uuid=True), ForeignKey("tenants.id"), nullable=False)
    
    # Job details
    job_title = Column(String(500), nullable=False)
    company = Column(String(255), nullable=False)
    job_description = Column(Text)
    job_url = Column(String(1000))
    location = Column(String(255))
    salary_min = Column(Integer)
    salary_max = Column(Integer)
    
    # Application tracking
    current_stage = Column(SQLEnum(ApplicationStage), default=ApplicationStage.DRAFT)
    applied_date = Column(DateTime(timezone=True))
    last_activity = Column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))
    
    # Scoring
    job_match_score = Column(Float, default=0.0)
    score_explanation = Column(JSON)
    
    # Metadata
    created_at = Column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))
    updated_at = Column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), onupdate=lambda: datetime.now(timezone.utc))
    is_active = Column(Boolean, default=True)

class ApplicationEvent(Base):
    __tablename__ = "application_events"
    
    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    application_id = Column(UUID(as_uuid=True), ForeignKey("applications.id"), nullable=False)
    tenant_id = Column(UUID(as_uuid=True), ForeignKey("tenants.id"), nullable=False)
    
    # Event details
    source = Column(String(50), nullable=False)
    event_type = Column(String(100), nullable=False)
    intent = Column(SQLEnum(EventIntent), default=EventIntent.NONE)
    intent_confidence = Column(Float, default=0.0)
    
    # Content
    subject = Column(String(1000))
    body = Column(Text)
    sender = Column(String(255))
    raw_payload = Column(JSON)
    
    # Processing
    processed_at = Column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))
    stage_before = Column(SQLEnum(ApplicationStage))
    stage_after = Column(SQLEnum(ApplicationStage))
    
    created_at = Column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))

class StageSnapshot(Base):
    __tablename__ = "stage_snapshots"
    
    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    application_id = Column(UUID(as_uuid=True), ForeignKey("applications.id"), nullable=False)
    tenant_id = Column(UUID(as_uuid=True), ForeignKey("tenants.id"), nullable=False)
    
    stage = Column(SQLEnum(ApplicationStage), nullable=False)
    entered_at = Column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))
    trigger_event_id = Column(UUID(as_uuid=True), ForeignKey("application_events.id"))

class ReasonRecord(Base):
    __tablename__ = "reason_records"
    
    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    application_id = Column(UUID(as_uuid=True), ForeignKey("applications.id"), nullable=False)
    tenant_id = Column(UUID(as_uuid=True), ForeignKey("tenants.id"), nullable=False)
    
    reason_code = Column(String(100), nullable=False)
    source = Column(SQLEnum(ReasonSource), nullable=False)
    confidence = Column(Float, default=1.0)
    free_text_feedback = Column(Text)
    evidence = Column(JSON)
    expires_at = Column(DateTime(timezone=True))
    
    created_at = Column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))

class CoachCard(Base):
    __tablename__ = "coach_cards"
    
    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tenant_id = Column(UUID(as_uuid=True), ForeignKey("tenants.id"), nullable=False)
    reason_record_id = Column(UUID(as_uuid=True), ForeignKey("reason_records.id"), nullable=False)
    
    # Card content
    title = Column(String(200), nullable=False)
    duration_minutes = Column(Integer, default=20)
    actions = Column(JSON)
    resources = Column(JSON)
    
    # Personalization
    tailored_content = Column(Text)
    priority = Column(Integer, default=1)
    
    # Metadata
    created_at = Column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))
    viewed_at = Column(DateTime(timezone=True))
    completed_at = Column(DateTime(timezone=True))

# Pydantic Models for API
class ApplicationCreate(BaseModel):
    job_title: str
    company: str
    job_description: Optional[str] = None
    job_url: Optional[str] = None
    location: Optional[str] = None
    salary_min: Optional[int] = None
    salary_max: Optional[int] = None

class ApplicationResponse(BaseModel):
    id: str
    job_title: str
    company: str
    current_stage: ApplicationStage
    job_match_score: float
    score_explanation: Optional[Dict[str, Any]] = None
    applied_date: Optional[datetime] = None
    last_activity: datetime
    created_at: datetime
    
    class Config:
        from_attributes = True
        
    @classmethod
    def from_orm(cls, obj):
        return cls(
            id=str(obj.id),
            job_title=obj.job_title,
            company=obj.company,
            current_stage=obj.current_stage,
            job_match_score=obj.job_match_score,
            score_explanation=obj.score_explanation,
            applied_date=obj.applied_date,
            last_activity=obj.last_activity,
            created_at=obj.created_at
        )

class EventResponse(BaseModel):
    id: str
    source: str
    event_type: str
    intent: EventIntent
    intent_confidence: float
    subject: Optional[str] = None
    processed_at: datetime
    stage_before: Optional[ApplicationStage] = None
    stage_after: Optional[ApplicationStage] = None
    
    class Config:
        from_attributes = True
        
    @classmethod
    def from_orm(cls, obj):
        return cls(
            id=str(obj.id),
            source=obj.source,
            event_type=obj.event_type,
            intent=obj.intent,
            intent_confidence=obj.intent_confidence,
            subject=obj.subject,
            processed_at=obj.processed_at,
            stage_before=obj.stage_before,
            stage_after=obj.stage_after
        )

class CoachCardResponse(BaseModel):
    id: str
    title: str
    duration_minutes: int
    actions: List[str]
    resources: List[Dict[str, str]]
    tailored_content: Optional[str] = None
    priority: int
    created_at: datetime
    
    class Config:
        from_attributes = True
        
    @classmethod
    def from_orm(cls, obj):
        return cls(
            id=str(obj.id),
            title=obj.title,
            duration_minutes=obj.duration_minutes,
            actions=obj.actions,
            resources=obj.resources,
            tailored_content=obj.tailored_content,
            priority=obj.priority,
            created_at=obj.created_at
        )