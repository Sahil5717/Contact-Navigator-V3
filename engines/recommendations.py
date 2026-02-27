"""
EY ServiceEdge — Recommendation Engine
Reusable module that maps diagnostic findings → initiative recommendations.
Called by any page to generate contextual "so what / what to do" insights.

Usage:
    from engines.recommendations import get_recommendations
    recs = get_recommendations('benchmarking', diagnostic_data, initiatives, data)
"""


# ═══════════════════════════════════════════════════════════════
#  LEVER MAPPING: Maps diagnostic signals to initiative levers
# ═══════════════════════════════════════════════════════════════

# Maps diagnostic signal types to the initiative levers that address them
SIGNAL_TO_LEVER = {
    'high_aht': ['aht_reduction', 'automation', 'process_improvement'],
    'low_fcr': ['fcr_improvement', 'knowledge_mgmt', 'agent_assist'],
    'low_csat': ['csat_improvement', 'quality', 'agent_assist'],
    'high_cost': ['cost_reduction', 'automation', 'self_service'],
    'high_repeat': ['fcr_improvement', 'process_improvement', 'knowledge_mgmt'],
    'high_escalation': ['aht_reduction', 'agent_assist', 'training'],
    'low_self_service': ['self_service', 'automation', 'channel_shift'],
    'high_abandon': ['automation', 'workforce_optimization', 'channel_shift'],
    'maturity_gap': ['process_improvement', 'automation', 'knowledge_mgmt'],
    'channel_mismatch': ['channel_shift', 'self_service', 'automation'],
    'friction_hotspot': ['process_improvement', 'aht_reduction', 'automation'],
    'cost_outlier': ['cost_reduction', 'automation', 'self_service'],
    'benchmark_gap': ['aht_reduction', 'fcr_improvement', 'automation'],
    'workforce_imbalance': ['workforce_optimization', 'cost_reduction', 'training'],
}

# Maps page context to the most relevant signal types
PAGE_SIGNALS = {
    'executive_summary': ['high_cost', 'low_csat', 'high_aht', 'low_fcr'],
    'benchmarking': ['benchmark_gap', 'high_aht', 'low_fcr', 'low_csat', 'high_cost'],
    'maturity': ['maturity_gap', 'low_self_service', 'channel_mismatch'],
    'heatmap': ['friction_hotspot', 'high_aht', 'low_csat', 'high_escalation'],
    'friction_map': ['friction_hotspot', 'high_repeat', 'high_abandon', 'channel_mismatch'],
    'gap_analysis': ['benchmark_gap', 'low_fcr', 'high_aht', 'low_csat'],
    'cost_analysis': ['cost_outlier', 'high_cost', 'workforce_imbalance'],
    'self_service': ['low_self_service', 'automation', 'channel_mismatch'],
    'channel_strategy': ['channel_mismatch', 'low_self_service', 'cost_outlier'],
    'impact_dashboard': ['high_cost', 'low_csat', 'low_fcr', 'high_aht'],
}


def get_recommendations(page_context, data, diagnostic, initiatives, waterfall=None, max_recs=5):
    """
    Get contextual recommendations for a specific page.

    Args:
        page_context: str — page identifier (e.g., 'benchmarking', 'cost_analysis')
        data: dict — ETL output (queues, roles, params, benchmarks)
        diagnostic: dict — diagnostic engine output
        initiatives: list — scored initiatives
        waterfall: dict — waterfall output (optional)
        max_recs: int — max recommendations to return

    Returns:
        dict with:
            'headline': str — provocative one-liner
            'key_findings': list — top diagnostic findings for this page
            'recommendations': list of {initiative, rationale, impact, priority}
            'opportunity_size': dict — quantified opportunity
    """
    signals = _detect_signals(page_context, data, diagnostic, waterfall)
    relevant_levers = set()
    for sig in signals:
        relevant_levers.update(SIGNAL_TO_LEVER.get(sig['type'], []))

    # Score initiatives by relevance to detected signals
    scored = []
    enabled = [i for i in initiatives if i.get('enabled')]
    for init in enabled:
        lever = init.get('lever', '')
        relevance = 0
        if lever in relevant_levers:
            relevance += 3
        # Boost by impact
        relevance += min(2, init.get('_fteImpact', 0) / max(data.get('totalFTE', 1), 1) * 20)
        # Boost by match score
        relevance += init.get('matchScore', 0) / 100
        if relevance > 0:
            scored.append((relevance, init))

    scored.sort(key=lambda x: x[0], reverse=True)
    top = scored[:max_recs]

    # Build recommendations
    recommendations = []
    for rel, init in top:
        recommendations.append({
            'id': init['id'],
            'name': init['name'],
            'layer': init.get('layer', ''),
            'lever': init.get('lever', ''),
            'rationale': _build_rationale(init, signals),
            'fte_impact': round(init.get('_fteImpact', 0), 1),
            'annual_saving': round(init.get('_annualSaving', 0)),
            'priority': 'high' if rel > 4 else 'medium' if rel > 2 else 'low',
            'relevance_score': round(rel, 2),
        })

    # Build headline
    headline = _build_headline(page_context, signals, data, waterfall)

    # Build key findings
    key_findings = [{'signal': s['type'], 'description': s['description'],
                     'metric': s.get('metric', ''), 'value': s.get('value', ''),
                     'severity': s.get('severity', 'medium')} for s in signals[:5]]

    # Opportunity sizing
    opportunity = _size_opportunity(page_context, signals, data, waterfall, recommendations)

    return {
        'headline': headline,
        'key_findings': key_findings,
        'recommendations': recommendations,
        'opportunity_size': opportunity,
        'signal_count': len(signals),
        'page_context': page_context,
    }


def _detect_signals(page_context, data, diagnostic, waterfall):
    """Detect diagnostic signals relevant to a page context."""
    signals = []
    queues = data.get('queues', [])
    benchmarks = data.get('benchmarks', {})
    params = data.get('params', {})
    total_vol = max(data.get('totalVolume', 1), 1)
    total_fte = max(data.get('totalFTE', 1), 1)

    bm_defaults = benchmarks.get('_defaults', {})

    # ── AHT signals ──
    avg_aht = data.get('avgAHT', 0)  # minutes
    bm_aht = bm_defaults.get('AHT', {}).get('_default', 6.0)
    if avg_aht > bm_aht * 1.15:
        pct_above = round((avg_aht / bm_aht - 1) * 100)
        signals.append({
            'type': 'high_aht', 'severity': 'high' if pct_above > 30 else 'medium',
            'description': f'Average handle time is {pct_above}% above benchmark ({avg_aht:.1f} min vs {bm_aht:.1f} min)',
            'metric': 'AHT', 'value': f'{avg_aht:.1f} min', 'gap_pct': pct_above,
        })

    # ── FCR signals ──
    avg_fcr = data.get('avgFCR', 0)
    bm_fcr = bm_defaults.get('FCR', {}).get('_default', 0.75)
    if avg_fcr < bm_fcr * 0.90:
        gap = round((bm_fcr - avg_fcr) * 100)
        signals.append({
            'type': 'low_fcr', 'severity': 'high' if gap > 10 else 'medium',
            'description': f'First contact resolution is {gap}pp below benchmark ({avg_fcr:.0%} vs {bm_fcr:.0%})',
            'metric': 'FCR', 'value': f'{avg_fcr:.0%}', 'gap_pct': gap,
        })

    # ── CSAT signals ──
    avg_csat = data.get('avgCSAT', 0)
    bm_csat = bm_defaults.get('CSAT', {}).get('_default', 3.8)
    if avg_csat < bm_csat * 0.92:
        gap = round(bm_csat - avg_csat, 2)
        signals.append({
            'type': 'low_csat', 'severity': 'high' if gap > 0.5 else 'medium',
            'description': f'Customer satisfaction {gap:.2f} points below benchmark ({avg_csat:.2f} vs {bm_csat:.2f})',
            'metric': 'CSAT', 'value': f'{avg_csat:.2f}', 'gap': gap,
        })

    # ── Cost signals ──
    avg_cpc = data.get('avgCPC', 0)
    bm_cpc = bm_defaults.get('CPC', {}).get('_default', 5.0)
    if avg_cpc > bm_cpc * 1.20:
        pct_above = round((avg_cpc / max(bm_cpc, 0.01) - 1) * 100)
        signals.append({
            'type': 'high_cost', 'severity': 'high' if pct_above > 40 else 'medium',
            'description': f'Cost per contact is {pct_above}% above benchmark (${avg_cpc:.2f} vs ${bm_cpc:.2f})',
            'metric': 'CPC', 'value': f'${avg_cpc:.2f}', 'gap_pct': pct_above,
        })

    # ── Repeat contact signals ──
    repeat_queues = [q for q in queues if q.get('repeat', 0) > 0.15]
    if repeat_queues:
        avg_repeat = sum(q['repeat'] * q['volume'] for q in repeat_queues) / max(sum(q['volume'] for q in repeat_queues), 1)
        signals.append({
            'type': 'high_repeat', 'severity': 'high' if avg_repeat > 0.20 else 'medium',
            'description': f'{len(repeat_queues)} queues have repeat rates above 15% (avg {avg_repeat:.0%})',
            'metric': 'Repeat Rate', 'value': f'{avg_repeat:.0%}',
        })

    # ── Escalation signals ──
    esc_queues = [q for q in queues if q.get('escalation', 0) > 0.10]
    if esc_queues:
        avg_esc = sum(q['escalation'] * q['volume'] for q in esc_queues) / max(sum(q['volume'] for q in esc_queues), 1)
        signals.append({
            'type': 'high_escalation', 'severity': 'medium',
            'description': f'{len(esc_queues)} queues have escalation rates above 10% (avg {avg_esc:.0%})',
            'metric': 'Escalation Rate', 'value': f'{avg_esc:.0%}',
        })

    # ── Self-service signals ──
    ss_channels = {'App/Self-Service', 'IVR'}
    ss_vol = sum(q['volume'] for q in queues if q['channel'] in ss_channels)
    ss_pct = ss_vol / total_vol
    if ss_pct < 0.25:
        signals.append({
            'type': 'low_self_service', 'severity': 'high' if ss_pct < 0.15 else 'medium',
            'description': f'Self-service channel adoption is only {ss_pct:.0%} of total volume — significant deflection opportunity exists',
            'metric': 'Self-Service %', 'value': f'{ss_pct:.0%}',
        })

    # ── Channel mismatch signals (from diagnostic) ──
    mismatches = diagnostic.get('mismatch', [])
    if mismatches:
        signals.append({
            'type': 'channel_mismatch', 'severity': 'medium',
            'description': f'{len(mismatches)} intent-channel combinations show complexity-capability mismatch',
            'metric': 'Mismatches', 'value': str(len(mismatches)),
        })

    # ── Problem areas from diagnostic ──
    problem_areas = diagnostic.get('problemAreas', [])
    for pa in problem_areas[:3]:
        signals.append({
            'type': 'friction_hotspot', 'severity': 'high' if pa.get('score', 0) < 40 else 'medium',
            'description': f'{pa.get("queue", "Unknown")}: {pa.get("worstMetric", "")} rated {pa.get("rating", "")}',
            'metric': pa.get('worstMetric', ''), 'value': pa.get('rating', ''),
        })

    # ── Waterfall opportunity ──
    if waterfall:
        total_saving = waterfall.get('totalSaving', 0)
        total_red = waterfall.get('totalReduction', 0)
        if total_saving > 0:
            signals.append({
                'type': 'cost_outlier', 'severity': 'high',
                'description': f'${total_saving:,.0f} total savings opportunity identified across {total_red} FTE reduction',
                'metric': 'Total Savings', 'value': f'${total_saving:,.0f}',
            })

    # Filter to signals relevant for this page
    page_signal_types = set(PAGE_SIGNALS.get(page_context, []))
    if page_signal_types:
        relevant = [s for s in signals if s['type'] in page_signal_types]
        # Also include high-severity signals regardless
        for s in signals:
            if s['severity'] == 'high' and s not in relevant:
                relevant.append(s)
        signals = relevant

    # Sort by severity
    severity_order = {'high': 0, 'medium': 1, 'low': 2}
    signals.sort(key=lambda s: severity_order.get(s['severity'], 2))

    return signals


def _build_rationale(init, signals):
    """Build a human-readable rationale linking an initiative to detected signals."""
    lever = init.get('lever', '')
    name = init.get('name', '')

    # Find which signals this initiative addresses
    addressed = []
    for sig in signals:
        if lever in SIGNAL_TO_LEVER.get(sig['type'], []):
            addressed.append(sig['description'].split('(')[0].strip())

    if addressed:
        return f"Addresses: {'; '.join(addressed[:2])}"
    return f"Contributes to {init.get('layer', 'transformation')} improvement"


def _build_headline(page_context, signals, data, waterfall):
    """Build a provocative headline for the page."""
    total_cost = data.get('totalCost', 0)
    total_fte = data.get('totalFTE', 0)

    high_signals = [s for s in signals if s['severity'] == 'high']

    headlines = {
        'executive_summary': lambda: (
            f"${waterfall.get('totalSaving', 0):,.0f} savings opportunity with {waterfall.get('totalReduction', 0)} FTE transformation"
            if waterfall else f"Contact centre operating at ${total_cost:,.0f} with {len(high_signals)} critical improvement areas"
        ),
        'benchmarking': lambda: (
            f"{len([s for s in signals if s['type'] == 'benchmark_gap'])} metrics trailing benchmark — "
            f"closing these gaps could unlock significant FTE and cost savings"
        ),
        'maturity': lambda: (
            f"Current maturity level limits automation and self-service potential — "
            f"targeted investments could accelerate transformation readiness"
        ),
        'heatmap': lambda: (
            f"{len([s for s in signals if s['type'] == 'friction_hotspot'])} friction hotspots identified — "
            f"concentrated in high-volume queues driving avoidable cost"
        ),
        'friction_map': lambda: (
            f"Repeat contacts and abandonment are creating {sum(1 for s in signals if s['type'] in ('high_repeat', 'high_abandon'))} friction signals — "
            f"addressable through targeted process and automation improvements"
        ),
        'gap_analysis': lambda: (
            f"Performance gaps across {len(signals)} metrics — each gap maps directly to specific improvement levers"
        ),
        'cost_analysis': lambda: (
            f"${total_cost:,.0f} annual operating cost with {len([s for s in signals if s['type'] == 'cost_outlier'])} "
            f"cost concentration areas — structural optimization opportunities exist"
        ),
        'self_service': lambda: (
            f"Self-service adoption at {next((s['value'] for s in signals if s['type'] == 'low_self_service'), 'low')} — "
            f"significant deflection potential across multiple intent categories"
        ),
        'channel_strategy': lambda: (
            f"Channel mix optimization could shift {next((s['value'] for s in signals if s['type'] == 'channel_mismatch'), 'several')} "
            f"mismatched intent-channel combinations to lower-cost channels"
        ),
        'impact_dashboard': lambda: (
            f"${waterfall.get('totalNPV', 0):,.0f} NPV business case with {waterfall.get('irr', 0):.0f}% IRR — "
            f"transformation pays back in {waterfall.get('payback', 0):.1f} years"
            if waterfall else f"Complete business case summary"
        ),
    }

    builder = headlines.get(page_context, lambda: f"{len(signals)} improvement signals detected")
    try:
        return builder()
    except Exception:
        return f"{len(signals)} improvement areas identified for this analysis"


def _size_opportunity(page_context, signals, data, waterfall, recommendations):
    """Quantify the opportunity for this page context."""
    total_saving = sum(r.get('annual_saving', 0) for r in recommendations)
    total_fte = sum(r.get('fte_impact', 0) for r in recommendations)

    return {
        'annual_saving': round(total_saving),
        'fte_impact': round(total_fte, 1),
        'initiative_count': len(recommendations),
        'signal_count': len(signals),
        'high_severity_count': len([s for s in signals if s['severity'] == 'high']),
    }


# ═══════════════════════════════════════════════════════════════
#  INDUSTRY STARTER PACKS
# ═══════════════════════════════════════════════════════════════

INDUSTRY_CONFIGS = {
    'telecommunications': {
        'label': 'Telecommunications',
        'intents': [
            'Billing & Payments', 'Technical Support', 'Network Outage', 'Plan Change',
            'Device Troubleshooting', 'Service Cancellation', 'Roaming', 'Data Usage',
            'Contract Renewal', 'Complaints', 'New Connection', 'SIM Replacement',
            'Number Portability', 'Value-Added Services', 'General Enquiry',
        ],
        'benchmarks': {
            'AHT': {'Voice': 5.0, 'Chat': 8.0, 'Email': 12.0, '_default': 6.0},
            'FCR': {'Voice': 0.78, 'Chat': 0.80, 'Email': 0.75, '_default': 0.75},
            'CSAT': {'Voice': 4.0, 'Chat': 4.0, 'Email': 3.8, '_default': 3.8},
            'CPC': {'Voice': 8.50, 'Chat': 5.00, 'Email': 4.00, '_default': 5.0},
        },
    },
    'industrial_products': {
        'label': 'Industrial Products',
        'intents': [
            'Product Inquiry', 'Order Status', 'Technical Support', 'Warranty Claims',
            'Parts & Spares', 'Installation Support', 'Maintenance Scheduling',
            'Billing & Invoicing', 'Returns & Replacements', 'Safety & Compliance',
            'Delivery Tracking', 'Account Management', 'Complaints', 'General Enquiry',
        ],
        'benchmarks': {
            'AHT': {'Voice': 7.0, 'Chat': 10.0, 'Email': 15.0, '_default': 8.0},
            'FCR': {'Voice': 0.72, 'Chat': 0.70, 'Email': 0.68, '_default': 0.70},
            'CSAT': {'Voice': 3.8, 'Chat': 3.7, 'Email': 3.5, '_default': 3.6},
            'CPC': {'Voice': 12.00, 'Chat': 7.50, 'Email': 6.00, '_default': 8.0},
        },
    },
    'automotive': {
        'label': 'Automotive',
        'intents': [
            'Vehicle Purchase Inquiry', 'Service Booking', 'Warranty Claims',
            'Parts & Accessories', 'Recall Notifications', 'Financing & Leasing',
            'Roadside Assistance', 'Vehicle Delivery', 'Insurance',
            'Trade-In Valuation', 'Test Drive Booking', 'Complaints',
            'Connected Vehicle Support', 'General Enquiry',
        ],
        'benchmarks': {
            'AHT': {'Voice': 6.5, 'Chat': 9.0, 'Email': 14.0, '_default': 7.5},
            'FCR': {'Voice': 0.74, 'Chat': 0.72, 'Email': 0.70, '_default': 0.72},
            'CSAT': {'Voice': 4.0, 'Chat': 3.9, 'Email': 3.6, '_default': 3.8},
            'CPC': {'Voice': 10.00, 'Chat': 6.50, 'Email': 5.00, '_default': 7.0},
        },
    },
    'manufacturing': {
        'label': 'Manufacturing',
        'intents': [
            'Order Management', 'Production Scheduling', 'Quality Issues',
            'Supply Chain Inquiry', 'Technical Specifications', 'Logistics & Shipping',
            'Billing & Payments', 'Warranty & Returns', 'Equipment Support',
            'Compliance & Certifications', 'New Customer Onboarding',
            'Account Management', 'Complaints', 'General Enquiry',
        ],
        'benchmarks': {
            'AHT': {'Voice': 8.0, 'Chat': 11.0, 'Email': 16.0, '_default': 9.0},
            'FCR': {'Voice': 0.70, 'Chat': 0.68, 'Email': 0.65, '_default': 0.68},
            'CSAT': {'Voice': 3.7, 'Chat': 3.6, 'Email': 3.4, '_default': 3.5},
            'CPC': {'Voice': 14.00, 'Chat': 8.00, 'Email': 7.00, '_default': 9.5},
        },
    },
}


def get_industry_config(industry_key):
    """Get industry configuration by key."""
    key = industry_key.lower().replace(' ', '_') if industry_key else 'telecommunications'
    # Try exact match first, then fuzzy
    if key in INDUSTRY_CONFIGS:
        return INDUSTRY_CONFIGS[key]
    for k, v in INDUSTRY_CONFIGS.items():
        if key in k or k in key:
            return v
    return INDUSTRY_CONFIGS.get('telecommunications')


def get_available_industries():
    """Get list of available industries."""
    return [{'key': k, 'label': v['label']} for k, v in INDUSTRY_CONFIGS.items()]
