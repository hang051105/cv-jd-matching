"""Thresholded cosine-to-factor mapping, affine only above the threshold.

When minimum is positive, the threshold introduces a deliberate jump from 0.
"""
from decimal import Decimal


def semantic_similarity_to_factor(similarity, threshold, minimum, maximum):
    s, threshold, minimum, maximum = map(lambda x: Decimal(str(x)), (similarity, threshold, minimum, maximum))
    if not all(x.is_finite() for x in (s, threshold, minimum, maximum)) or not 0 <= threshold < 1 or not 0 <= minimum <= maximum <= 1:
        raise ValueError('Invalid thresholded semantic policy')
    if s < threshold:
        return Decimal(0)
    s = min(s, Decimal(1))
    return minimum + (s-threshold)/(1-threshold)*(maximum-minimum)
