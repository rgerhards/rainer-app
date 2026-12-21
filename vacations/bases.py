def accommodation_bases(stays):
    """Return the located accommodation for trips with exactly one linked property."""
    accommodations = {}
    ambiguous = set()
    for stay in stays:
        trip_id = stay.vacation_id
        previous = accommodations.setdefault(trip_id, stay.accommodation)
        if previous.pk != stay.accommodation_id:
            ambiguous.add(trip_id)
    return {
        trip_id: accommodation
        for trip_id, accommodation in accommodations.items()
        if trip_id not in ambiguous and accommodation.latitude is not None
    }
