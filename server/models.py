from pydantic import BaseModel
from enum import Enum
from typing import Optional


class PersonalityType(str, Enum):
    FRIEND = "friend"
    GIRLFRIEND = "girlfriend"
    HR = "hr"
    TUTOR = "tutor"


class SessionType(str, Enum):
    LANGUAGE_PRACTICE = "language_practice"
    INTERVIEW_PREP = "interview_preparation"


class ProficiencyLevel(int, Enum):
    BEGINNER = 1
    ELEMENTARY = 2
    INTERMEDIATE = 3
    ADVANCED = 4
    FLUENT = 5


class ChatRequest(BaseModel):
    session_id: str
    personality: PersonalityType
    message: str
    proficiency_level: int = 1  # 1-5
    session_type: str = "language_practice"  # "language_practice" | "interview_preparation"
    user_id: Optional[str] = None  # required for interview_preparation to fetch resume/JD


class ChatResponse(BaseModel):
    reply: str
    corrections: list[str]
    topic_suggestion: Optional[str] = None
    updated_profile: Optional[dict] = None


class TTSRequest(BaseModel):
    text: str
    voice: str = "en_US-lessac-medium"


class ProfileUpdate(BaseModel):
    proficiency_level: Optional[int] = None
    preferred_personality: Optional[str] = None
    total_sessions: Optional[int] = None


class SessionSave(BaseModel):
    user_id: str
    personality: str
    session_type: str
    messages: list  # list of message dicts
