from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from .matcher import score, tokenize
from .models import Catalog, Category, Service


@dataclass(frozen=True)
class ServiceMatch:
    service_id: str
    name: str
    category: str
    url: str
    score: float


def _searchable_text(service: Service, category: Category) -> str:
    parts = [service.name, category.name]
    for package in service.packages:
        parts.append(package.name)
        for option in package.options:
            parts.append(option.name)
            parts.extend(option.values)
    return " ".join(parts)


class CatalogIndex:
    def __init__(self, catalog: Catalog) -> None:
        self._entries: list[tuple[Service, Category, str]] = [
            (service, category, _searchable_text(service, category))
            for category in catalog.categories
            for service in category.services
        ]
        self._by_id = {service.id: service for service, _, _ in self._entries}

    @classmethod
    def load(cls, path: Path) -> CatalogIndex:
        return cls(Catalog.from_dict(json.loads(path.read_text(encoding="utf-8"))))

    def get(self, service_id: str) -> Service | None:
        return self._by_id.get(service_id)

    def _rank(self, query: str) -> list[ServiceMatch]:
        query_tokens = tokenize(query)
        matches = [
            ServiceMatch(
                service_id=service.id,
                name=service.name,
                category=category.name,
                url=service.url,
                score=score(query_tokens, text),
            )
            for service, category, text in self._entries
        ]
        matches.sort(key=lambda match: (-match.score, match.name.lower()))
        return matches

    def search(self, query: str, limit: int = 10) -> list[ServiceMatch]:
        return self._rank(query)[:limit]

    def match_problem(self, description: str, limit: int = 5) -> list[ServiceMatch]:
        matches = [match for match in self._rank(description) if match.score > 0]
        return matches[:limit]
