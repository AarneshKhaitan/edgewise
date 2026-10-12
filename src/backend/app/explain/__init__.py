"""Wave 4 Phase 9: the explanation pipeline (WAVE-04-ACCEPTANCE §4–§5, B20).

Disabled by default. The database is the boundary: jobs, attempts, money and explanations are
written only through the SECURITY DEFINER procedures of record §17, and this package orchestrates
them in the order the record fixes — bind, reserve and commit, then call, then settle.
"""
