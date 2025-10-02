from sqlalchemy import Column, String, DateTime, Integer, Text, Float, JSON, Boolean, ForeignKey, Index, Enum as SQLEnum
from sqlalchemy.orm import relationship
from sqlalchemy.ext.declarative import declarative_base
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy import Text  # Use Text instead of VECTOR for now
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

# Database Models
class Tenant(Base):
    __tablename__ = "tenants"
    
    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    name = Column(String(255), nullable=False)
    email = Column(String(255), unique=True, nullable=False)
    encrypted_credentials = Column(JSON)
    created_at = Column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))
    updated_at = Column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), onupdate=lambda: datetime.now(timezone.utc))
    is_active = Column(Boolean, default=True)
    
    # Relationships
    applications = relationship("Application", back_populates="tenant")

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
    score_explanation = Column(JSON)  # Top 3 features
    
    # Metadata
    created_at = Column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))
    updated_at = Column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), onupdate=lambda: datetime.now(timezone.utc))
    is_active = Column(Boolean, default=True)
    
    # Relationships
    tenant = relationship("Tenant", back_populates="applications")
    events = relationship("ApplicationEvent", back_populates="application")
    stage_snapshots = relationship("StageSnapshot", back_populates="application")
    reason_records = relationship("ReasonRecord", back_populates="application")
    
    # Indexes
    __table_args__ = (
        Index("idx_tenant_stage", "tenant_id", "current_stage"),
        Index("idx_tenant_active", "tenant_id", "is_active"),
        Index("idx_last_activity", "last_activity"),
    )

class ApplicationEvent(Base):
    __tablename__ = "application_events"
    
    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    application_id = Column(UUID(as_uuid=True), ForeignKey("applications.id"), nullable=False)
    tenant_id = Column(UUID(as_uuid=True), ForeignKey("tenants.id"), nullable=False)
    
    # Event details
    source = Column(String(50), nullable=False)  # email, portal, calendar, manual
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
    
    # Relationships
    application = relationship("Application", back_populates="events")
    
    # Indexes
    __table_args__ = (
        Index("idx_app_processed", "application_id", "processed_at"),
        Index("idx_tenant_event_source", "tenant_id", "source"),
    )

class StageSnapshot(Base):
    __tablename__ = "stage_snapshots"
    
    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    application_id = Column(UUID(as_uuid=True), ForeignKey("applications.id"), nullable=False)
    tenant_id = Column(UUID(as_uuid=True), ForeignKey("tenants.id"), nullable=False)
    
    stage = Column(SQLEnum(ApplicationStage), nullable=False)
    entered_at = Column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))
    duration_hours = Column(Float)  # Time spent in this stage
    
    # Context
    trigger_event_id = Column(UUID(as_uuid=True), ForeignKey("application_events.id"))
    notes = Column(Text)
    
    # Relationships
    application = relationship("Application", back_populates="stage_snapshots")
    
    # Indexes
    __table_args__ = (
        Index("idx_app_stage_entered", "application_id", "entered_at"),
        Index("idx_tenant_stage", "tenant_id", "stage"),
    )

class ReasonRecord(Base):
    __tablename__ = "reason_records"
    
    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    application_id = Column(UUID(as_uuid=True), ForeignKey("applications.id"), nullable=False)
    tenant_id = Column(UUID(as_uuid=True), ForeignKey("tenants.id"), nullable=False)
    
    # Reason details
    reason_code = Column(String(100), nullable=False)
    confidence = Column(Float, default=1.0)
    source = Column(SQLEnum(ReasonSource), nullable=False)
    free_text_feedback = Column(Text)
    evidence = Column(JSON)  # Supporting evidence for inference
    
    # Metadata
    created_at = Column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))
    expires_at = Column(DateTime(timezone=True))  # For data retention
    
    # Relationships
    application = relationship("Application", back_populates="reason_records")
    coach_cards = relationship("CoachCard", back_populates="reason_record")
    
    # Indexes
    __table_args__ = (
        Index("idx_app_reason", "application_id", "reason_code"),
        Index("idx_tenant_reason_source", "tenant_id", "source"),
    )

class CoachCard(Base):
    __tablename__ = "coach_cards"
    
    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    reason_record_id = Column(UUID(as_uuid=True), ForeignKey("reason_records.id"), nullable=False)
    tenant_id = Column(UUID(as_uuid=True), ForeignKey("tenants.id"), nullable=False)
    
    # Card content
    title = Column(String(200), nullable=False)
    duration_minutes = Column(Integer, default=20)
    actions = Column(JSON)  # List of action items
    resources = Column(JSON)  # List of resources with labels and URLs
    
    # Personalization
    tailored_content = Column(Text)
    priority = Column(Integer, default=1)
    
    # Metadata
    created_at = Column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))
    viewed_at = Column(DateTime(timezone=True))
    completed_at = Column(DateTime(timezone=True))
    
    # Relationships
    reason_record = relationship("ReasonRecord", back_populates="coach_cards")

# Vector storage for RAG
class VectorDocument(Base):
    __tablename__ = "vector_documents"
    
    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tenant_id = Column(UUID(as_uuid=True), ForeignKey("tenants.id"), nullable=False)
    
    # Document details
    document_type = Column(String(50), nullable=False)  # resume, cover_letter, job_description, interview_note
    title = Column(String(500))
    content = Column(Text, nullable=False)
    document_metadata = Column(JSON)
    
    # Vector embedding (using Text for now instead of VECTOR)
    embedding = Column(Text)  # Placeholder - was VECTOR(1536) for OpenAI embeddings
    
    # Metadata
    created_at = Column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc))
    updated_at = Column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), onupdate=lambda: datetime.now(timezone.utc))
    
    # Indexes for document search (simplified for now)
    __table_args__ = (
        Index("idx_tenant_doc_type", "tenant_id", "document_type"),
    )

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