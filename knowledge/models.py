"""Data models for the knowledge pipeline."""

from dataclasses import dataclass, field


@dataclass
class Episode:
    id: str
    title: str
    guest: str
    episode_number: int | None
    url: str | None
    summary: str = ""
    guest_expertise: str = ""


@dataclass
class Insight:
    episode_id: str
    text: str
    topic: str = ""
    type: str = ""  # principle, story, framework, observation
    source_quote: str = ""


@dataclass
class Quote:
    episode_id: str
    speaker: str  # "guest" or "host"
    text: str
    topic: str = ""


@dataclass
class MentalModel:
    episode_id: str
    name: str
    description: str = ""
    context: str = ""


@dataclass
class Book:
    episode_id: str
    title: str
    author: str = ""


@dataclass
class EpisodeKnowledge:
    """Complete extracted knowledge for one episode."""
    episode: Episode
    insights: list[Insight] = field(default_factory=list)
    quotes: list[Quote] = field(default_factory=list)
    mental_models: list[MentalModel] = field(default_factory=list)
    books: list[Book] = field(default_factory=list)
    topics: list[str] = field(default_factory=list)
