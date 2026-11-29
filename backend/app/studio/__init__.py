"""Agent Studio: see exactly what each agent is programmed to do, and narrow it.

An administrator can only ever make an agent do less than it would (fewer tools, smaller caps, a
person asked before every step, more instructions to be careful), never more: a setting that would
widen what the scope guard, the permission policy or the kill switch allow is refused, and the
refusal is written to the audit log.
"""
