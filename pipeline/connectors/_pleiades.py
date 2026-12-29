# SPDX-License-Identifier: AGPL-3.0-only
"""The Pleiades place search shared by the gazetteer and the GIS connector."""

import xml.etree.ElementTree as ET

from pipeline.connectors.protocols.rest import RestProtocol

RSS = "{http://purl.org/rss/1.0/}"
RDF = "{http://www.w3.org/1999/02/22-rdf-syntax-ns#}"


async def search_places(
    rest: RestProtocol, query: str, limit: int, offset: int
) -> list[tuple[str, ET.Element]]:
    """Return the ID and the feed item of each place. A feed that cannot be read raises."""
    response = await rest.get_raw(
        "/search_rss",
        params={
            "SearchableText": query,
            "portal_type": "Place",
            "review_state": "published",
            "b_size": limit,
            "b_start": offset,
        },
    )
    root = ET.fromstring(response.text)
    if root.tag != f"{RDF}RDF":
        raise ValueError(f"Expected a Pleiades RDF feed, got <{root.tag}>")

    # RSS 1.0 puts the items next to the channel, not inside it.
    places = []
    for item in root.findall(f"{RSS}item")[:limit]:
        place_id = item.get(f"{RDF}about", "").partition("/places/")[2].rstrip("/")
        if place_id:
            places.append((place_id, item))
    return places
