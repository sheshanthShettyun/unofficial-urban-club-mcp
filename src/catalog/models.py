from __future__ import annotations

import re
from dataclasses import dataclass
from urllib.parse import urlparse


@dataclass(frozen=True)
class OptionGroup:
    name: str
    values: tuple[str, ...]


@dataclass(frozen=True)
class Package:
    name: str
    price: str
    options: tuple[OptionGroup, ...] = ()


@dataclass(frozen=True)
class Service:
    id: str
    name: str
    url: str
    packages: tuple[Package, ...] = ()


@dataclass(frozen=True)
class Category:
    name: str
    url: str
    services: tuple[Service, ...] = ()


@dataclass(frozen=True)
class Catalog:
    city: str
    crawled_at: str
    depth: str
    categories: tuple[Category, ...] = ()

    def to_dict(self) -> dict:
        return {
            "city": self.city,
            "crawled_at": self.crawled_at,
            "depth": self.depth,
            "categories": [
                {
                    "name": category.name,
                    "url": category.url,
                    "services": [
                        {
                            "id": service.id,
                            "name": service.name,
                            "url": service.url,
                            "packages": [
                                {
                                    "name": package.name,
                                    "price": package.price,
                                    "options": [
                                        {
                                            "name": option.name,
                                            "values": list(option.values),
                                        }
                                        for option in package.options
                                    ],
                                }
                                for package in service.packages
                            ],
                        }
                        for service in category.services
                    ],
                }
                for category in self.categories
            ],
        }

    @classmethod
    def from_dict(cls, data: dict) -> Catalog:
        return cls(
            city=data["city"],
            crawled_at=data["crawled_at"],
            depth=data["depth"],
            categories=tuple(
                Category(
                    name=category["name"],
                    url=category["url"],
                    services=tuple(
                        Service(
                            id=service["id"],
                            name=service["name"],
                            url=service["url"],
                            packages=tuple(
                                Package(
                                    name=package["name"],
                                    price=package["price"],
                                    options=tuple(
                                        OptionGroup(
                                            name=option["name"],
                                            values=tuple(option.get("values", ())),
                                        )
                                        for option in package.get("options", ())
                                    ),
                                )
                                for package in service.get("packages", ())
                            ),
                        )
                        for service in category.get("services", ())
                    ),
                )
                for category in data.get("categories", ())
            ),
        )


def slug_id(url: str) -> str:
    path = urlparse(url).path.strip("/").lower()
    return re.sub(r"[^a-z0-9]+", "-", path).strip("-")
