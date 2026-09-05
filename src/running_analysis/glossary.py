"""Plain-language definitions for every technical term the report prints.

The report is read by the athlete, not by a sports scientist, so every metric
name that appears in a tile, a table header or a chart title resolves to a
``Term`` here. ``short`` is the one-line gloss used for hover text at the point
of use; ``definition`` is the two-or-three sentence entry in the glossary
section; ``reference`` is the published interpretation range where one exists.

A term whose ``reference`` is ``None`` has no published threshold — that is a
statement about the literature, not an omission, and the report says so rather
than inventing a target. Population *distributions* live in ``norms``.

Two fields carry the report's answer to "so what": ``direction`` says which way
is the better way for the number to move, and ``improve`` says what actually
moves it. ``improve`` is training guidance, so it carries its own
``improve_source`` when the advice comes from somewhere other than the
definition's citation. A metric that is a dose (TRIMP), a position (percentile)
or individual variation (max heart rate) has no better direction, and its
``improve`` text says so rather than implying a target.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Term:
    """One technical term the report uses.

    Attributes:
        key: Stable identifier, used to look the term up from a report builder.
        name: Display name, as it appears in the report.
        unit: Unit of the quantity, or ``None`` for an index/ratio.
        short: One-line gloss (hover text). Kept under ~110 characters.
        definition: The glossary entry: what it measures and how to read it.
        direction: Which way is the better way for the value to move —
            ``'higher'``, ``'lower'``, ``'target'`` (aim for the published
            range, not an extreme) or ``'neither'`` (a dose, a position or
            individual variation, with no fitter direction).
        improve: What actually moves the number, in plain language. For a
            ``'neither'`` metric this says why there is nothing to chase.
        improve_source: Citation for ``improve`` when the training guidance
            comes from somewhere other than ``source``.
        reference: Published interpretation range, or ``None`` if none exists.
        source: Citation for the definition and the reference range.
    """

    key: str
    name: str
    unit: str | None
    short: str
    definition: str
    direction: str = 'neither'
    improve: str | None = None
    improve_source: str | None = None
    reference: str | None = None
    source: str | None = None


def _t(term: Term) -> tuple[str, Term]:
    return term.key, term


TERMS: dict[str, Term] = dict(
    [
        _t(
            Term(
                key='perf_index',
                name='Performance index',
                unit=None,
                short=(
                    'Speed adjusted for hills and heat, divided by the fraction '
                    'of heart-rate reserve it cost. Higher is fitter.'
                ),
                definition=(
                    'Grade- and temperature-neutralised speed per unit of '
                    'heart-rate reserve used. It answers "how fast was I for '
                    'the effort my heart was making", so a hot hilly run and a '
                    'cool flat one can be compared directly. It is an internal '
                    'index, not a physiological quantity: only its trend over '
                    'your own runs is meaningful.'
                ),
                direction='higher',
                improve=(
                    'The index rises when the same pace costs fewer heartbeats, so it '
                    'answers to aerobic base work — consistent weekly easy volume with '
                    'the hard days kept genuinely hard — rather than to running '
                    'everything faster. Judge it over ten runs: a single run moves with '
                    'heat, sleep and terrain.'
                ),
                improve_source='Seiler 2010, Int J Sports Physiol Perform 5(3):276-91.',
                reference=None,
                source='This report; see the analysis design spec.',
            )
        ),
        _t(
            Term(
                key='gap',
                name='Grade-adjusted pace (GAP)',
                unit='min/km',
                short=(
                    'The pace you would have run on flat ground for the same '
                    'metabolic cost.'
                ),
                definition=(
                    'Your pace re-expressed as the flat-ground pace that would '
                    'have cost the same energy, using the measured oxygen cost '
                    'of running on a slope. Uphill GAP is faster than raw pace, '
                    'downhill slower. Treadmill runs have no usable altitude, '
                    'so they are left unscored rather than guessed.'
                ),
                direction='lower',
                improve=(
                    'GAP is a pace, so lower is faster, and it falls as fitness rises. '
                    'Use it rather than raw pace to check that an easy day was actually '
                    'easy — a hilly run at an honest effort shows a much faster GAP '
                    'than its raw pace suggests.'
                ),
                reference='GAP faster than raw pace means net climbing.',
                source='Minetti et al. 2002, J Appl Physiol 93(3):1039-46.',
            )
        ),
        _t(
            Term(
                key='vdot',
                name='VDOT',
                unit='ml/kg/min',
                short=(
                    'A VO2max-like fitness number read off your best race-pace '
                    'effort rather than measured in a lab.'
                ),
                definition=(
                    'Daniels and Gilbert’s performance-derived fitness '
                    'number: the VO2max that would explain your best sustained '
                    'effort, given the oxygen cost of running at that speed. It '
                    'bundles true VO2max with running economy, so a lab test '
                    'and a VDOT rarely match exactly. It is the number your '
                    'pace zones are computed from.'
                ),
                direction='higher',
                improve=(
                    'VDOT answers to volume first and intensity second. Build the '
                    'weekly easy kilometres that raise the aerobic ceiling, then '
                    'sharpen with roughly 20-40 minutes a week at threshold pace plus '
                    'short intervals at your I pace. It moves over weeks rather than '
                    'days — a point or two per training block is a normal rate — and it '
                    'only updates here when you record a faster hard effort of 1500 m '
                    'or more, so re-test with a time trial or a race.'
                ),
                improve_source='Daniels 2013, Daniels’ Running Formula, 3rd ed.',
                reference=('Roughly comparable to a measured VO2max in ml/kg/min.'),
                source='Daniels & Gilbert 1979, Oxygen Power.',
            )
        ),
        _t(
            Term(
                key='hr_max',
                name='Max heart rate',
                unit='bpm',
                short=(
                    'The highest heart rate seen in your data — observed, not '
                    'predicted from your age.'
                ),
                definition=(
                    'The highest heart rate recorded across your activities and '
                    'daily wellness. It is used as the top of the heart-rate '
                    'reserve, so it matters for every zone and every TRIMP. If '
                    'you have not run a genuinely maximal effort recently, the '
                    'observed maximum sits below your true one and every '
                    'intensity number reads slightly low.'
                ),
                direction='neither',
                improve=(
                    'Max heart rate is not a fitness quantity and does not respond to '
                    'training: it declines slowly with age and scatters about ±10 bpm '
                    'between people of the same age. Treat it as the top anchor of your '
                    'zones, and let it update when a genuinely maximal effort records a '
                    'higher value.'
                ),
                reference=(
                    'Age-predicted maximum is 208 − 0.7 × age, but '
                    'individuals scatter about ±10 bpm around it.'
                ),
                source='Tanaka et al. 2001, J Am Coll Cardiol 37(1):153-6.',
            )
        ),
        _t(
            Term(
                key='hr_rest',
                name='Resting heart rate',
                unit='bpm',
                short=(
                    'The low end of your heart-rate reserve, taken as the 5th '
                    'percentile of your daily resting readings.'
                ),
                definition=(
                    'The bottom of the heart-rate reserve. This report takes '
                    'the 5th percentile of your daily resting heart rate rather '
                    'than the average, so an illness or a bad night does not '
                    'inflate it. That makes it a floor value: it reads a few '
                    'bpm below the daily average your watch shows you.'
                ),
                direction='lower',
                improve=(
                    'Resting heart rate drifts down over months of consistent aerobic '
                    'training and up with fatigue, illness, alcohol, heat and short '
                    'sleep. The slow fall is the fitness signal; a rise of 3+ bpm over '
                    'your own 28-day baseline for several days is a recovery signal, '
                    'and calls for an easier week rather than a harder one.'
                ),
                reference=(
                    'A rise of 3+ bpm over your own 28-day baseline is the '
                    'fatigue signal worth acting on.'
                ),
                source='Quer et al. 2020, PLOS ONE 15(2):e0227709.',
            )
        ),
        _t(
            Term(
                key='hr_reserve',
                name='Heart-rate reserve',
                unit='bpm',
                short=(
                    'Max heart rate minus resting heart rate — the working range '
                    'zones are cut from.'
                ),
                definition=(
                    'The span between resting and maximum heart rate. Zones are '
                    'percentages of this span rather than of max heart rate, '
                    'which keeps them comparable between people with different '
                    'resting rates.'
                ),
                direction='neither',
                improve=(
                    'The reserve is a scale for your zones, not a target. It only '
                    'widens as resting heart rate falls, because the top of it is fixed '
                    'by age and genetics.'
                ),
                reference='Z1 starts at 50% of reserve; Z5 tops out at 100%.',
                source='Karvonen et al. 1957, Ann Med Exp Biol Fenn 35(3):307-15.',
            )
        ),
        _t(
            Term(
                key='pace_zones',
                name='Pace zones (E/M/T/I/R)',
                unit='min/km',
                short=(
                    'Daniels training paces from your VDOT: Easy, Marathon, '
                    'Threshold, Interval, Repetition.'
                ),
                definition=(
                    'Five training paces derived from your VDOT, each with a '
                    'physiological purpose: E builds aerobic base, M is race '
                    'rehearsal, T sits at the lactate threshold, I develops '
                    'VO2max, R is neuromuscular speed. They are flat-ground '
                    'targets in cool conditions — on hills or in heat, run the '
                    'effort rather than the number.'
                ),
                direction='target',
                improve=(
                    'Zones are paces to run in, not to beat. They recompute themselves '
                    'as your VDOT changes, so the way to make them faster is to raise '
                    'VDOT — and in heat or on hills, run the effort the zone describes '
                    'rather than the number on the watch.'
                ),
                reference=None,
                source='Daniels 2013, Daniels’ Running Formula, 3rd ed.',
            )
        ),
        _t(
            Term(
                key='ef',
                name='Efficiency factor (EF)',
                unit='m/min per bpm',
                short=(
                    'Flat-equivalent metres covered per minute for each beat per '
                    'minute of heart rate. Rising EF means aerobic fitness.'
                ),
                definition=(
                    'Grade-adjusted speed divided by average heart rate: how far '
                    'you travel per heartbeat. Comparing EF between people is '
                    'meaningless because it scales with heart rate and running '
                    'economy, but a rising EF on your own easy runs is one of '
                    'the cleanest signals of improving aerobic fitness.'
                ),
                direction='higher',
                improve=(
                    'EF improves with the things that make you cheaper to run: '
                    'consistent easy aerobic volume, strength and plyometric work, and '
                    'a slightly higher cadence with less vertical bounce. Track it only '
                    'on your own easy runs, where pace and heart rate are both under '
                    'control.'
                ),
                improve_source='Barnes & Kilding 2015, Sports Med 45(1):37-56.',
                reference=None,
                source='Friel 2009, The Triathlete’s Training Bible.',
            )
        ),
        _t(
            Term(
                key='decoupling',
                name='Decoupling',
                unit='%',
                short=(
                    'How much your efficiency fell between the first and second '
                    'half of the run. Under 5% is well paced.'
                ),
                definition=(
                    'The drop in speed-per-heartbeat from the first half of a '
                    'run to the second, split by elapsed time. It measures '
                    'aerobic durability: a fit, well-fuelled, well-paced runner '
                    'holds efficiency to the end. It is only meaningful on long '
                    'steady efforts — intervals decouple by design.'
                ),
                direction='lower',
                improve=(
                    'Decoupling falls with aerobic base work: more time on genuinely '
                    'conversational long runs, carbohydrate from about an hour in, '
                    'drinking to thirst, and heat acclimation if you train warm. '
                    'Starting the long run slower is the single biggest lever.'
                ),
                reference='Under 5% on a long steady run is the usual target.',
                source='Friel 2009, The Triathlete’s Training Bible.',
            )
        ),
        _t(
            Term(
                key='hr_drift',
                name='Heart-rate drift',
                unit='%',
                short=(
                    'How much your heart rate climbed in the second half at the '
                    'same work rate.'
                ),
                definition=(
                    'The rise in average heart rate from the first to the second '
                    'half of a run. Heat, dehydration and fatigue all push it '
                    'up. Read it alongside decoupling: drift with stable pace is '
                    'cardiac drift, drift with falling pace is fatigue.'
                ),
                direction='lower',
                improve=(
                    'Drift answers to hydration, heat acclimation and pacing before it '
                    'answers to fitness. If pace held steady while heart rate climbed, '
                    'look at the conditions and your fluid intake; if pace fell as '
                    'well, you started too fast or went past your aerobic ceiling.'
                ),
                reference=None,
                source='Coyle & González-Alonso 2001, Exerc Sport Sci Rev 29(2):88-92.',
            )
        ),
        _t(
            Term(
                key='trimp',
                name='TRIMP',
                unit='arbitrary units',
                short=(
                    'Training impulse: every minute weighted by how hard it was, '
                    'so intensity and duration land on one scale.'
                ),
                definition=(
                    'Banister’s training impulse. Each minute is weighted '
                    'by an exponential function of the fraction of heart-rate '
                    'reserve used, so an hour easy and twenty minutes hard can '
                    'be compared. The weighting coefficients differ by sex. The '
                    'units are arbitrary — only ratios and trends mean anything.'
                ),
                direction='neither',
                improve=(
                    'TRIMP is a dose, not a score — more is not better. Use it to keep '
                    'week-to-week load moving in steps of roughly 10% rather than in '
                    'jumps, and to check that a recovery week is genuinely lighter than '
                    'the week before it.'
                ),
                improve_source='The "10% rule": Johnston 2003; Daniels 2013.',
                reference=None,
                source=(
                    'Banister 1991; Morton et al. 1990, J Appl Physiol 69(3):1171-7.'
                ),
            )
        ),
        _t(
            Term(
                key='acwr',
                name='Acute:chronic workload ratio (ACWR)',
                unit=None,
                short=(
                    'This week’s load divided by the last month’s. '
                    'Roughly 0.8–1.3 is the commonly cited window.'
                ),
                definition=(
                    'The ratio of a 7-day exponentially weighted load to a '
                    '28-day one: are you doing much more than you are used to? '
                    'The 0.8–1.3 "sweet spot" is widely quoted and widely '
                    'contested — later re-analyses found the injury-risk link '
                    'much weaker than first reported. Read the direction of '
                    'travel, not the third decimal.'
                ),
                direction='target',
                improve=(
                    'There is nothing to maximise here — the aim is to stay in the '
                    'window. Ramp weekly load in steps of about 10%, and if the ratio '
                    'spikes above 1.5, hold volume flat for a week rather than cutting '
                    'it to nothing, which drops the chronic load and sets up the next '
                    'spike.'
                ),
                reference='Sweet spot 0.8–1.3; above 1.5 is the classic spike.',
                source=(
                    'Gabbett 2016, Br J Sports Med 50(5):273-80; contested by '
                    'Impellizzeri et al. 2020, Br J Sports Med 54(23):1382-3.'
                ),
            )
        ),
        _t(
            Term(
                key='fitness',
                name='Fitness (Banister)',
                unit='arbitrary units',
                short=(
                    'The slow-decaying accumulation of your training load, '
                    'time constant 42 days.'
                ),
                definition=(
                    'The positive term of the Banister two-component model: '
                    'TRIMP accumulated with a 42-day decay. It rises slowly with '
                    'consistent training and falls slowly when you stop. '
                    'Descriptive only — the model was fitted to small groups of '
                    'athletes and its constants are not personalised to you.'
                ),
                direction='higher',
                improve=(
                    'It is an accumulation, so only consistent weeks raise it: one big '
                    'session barely moves it and a fortnight off visibly lowers it. For '
                    'this number, consistency beats intensity.'
                ),
                reference=None,
                source=(
                    'Banister et al. 1975; Busso 2003, '
                    'Med Sci Sports Exerc 35(7):1188-95.'
                ),
            )
        ),
        _t(
            Term(
                key='fatigue',
                name='Fatigue (Banister)',
                unit='arbitrary units',
                short=(
                    'The fast-decaying cost of recent training, time constant 7 days.'
                ),
                definition=(
                    'The negative term of the same model: the same TRIMP, '
                    'weighted more heavily and decaying with a 7-day constant. '
                    'It spikes after hard weeks and clears within a fortnight of '
                    'easing off.'
                ),
                direction='neither',
                improve=(
                    'Fatigue is meant to rise through a build block — that is what '
                    'training is. It clears in one to two easy weeks, so use it to time '
                    'a recovery week rather than to judge whether a week was good.'
                ),
                reference=None,
                source='Banister et al. 1975; Busso 2003.',
            )
        ),
        _t(
            Term(
                key='form',
                name='Form',
                unit='arbitrary units',
                short=(
                    'Fitness minus fatigue — the model’s guess at how ready '
                    'you are to perform today.'
                ),
                definition=(
                    'Fitness minus weighted fatigue. Negative form means you are '
                    'carrying more recent load than accumulated base, which is '
                    'normal mid-block and undesirable on race week. Its absolute '
                    'value has no units you should act on; its sign and swing do.'
                ),
                direction='neither',
                improve=(
                    'Form is a timing signal rather than a target: negative through a '
                    'build block, brought positive by a taper of one to three weeks '
                    'before a race. Keeping it positive year-round means never training '
                    'hard enough to build fitness in the first place.'
                ),
                reference='Negative in a build block, positive after a taper.',
                source='Banister et al. 1975; Busso 2003.',
            )
        ),
        _t(
            Term(
                key='easy_share',
                name='Easy share',
                unit='%',
                short=(
                    'Share of running time below Z3. Endurance programmes '
                    'converge on roughly 80%.'
                ),
                definition=(
                    'The fraction of your running time spent below the moderate '
                    'zone. Observational work on endurance athletes finds around '
                    '80% of sessions run easy, with hard work concentrated into '
                    'a small share rather than spread thin. Time spent in Z3 — '
                    'the "grey zone" — buys fatigue without much adaptation.'
                ),
                direction='target',
                improve=(
                    'The cheap fix is almost always slowing the easy runs, not adding '
                    'hard ones — most of the share is lost to Z3 creep on recovery '
                    'days. Run easy days to heart rate, and when a hill or the heat '
                    'pushes you up a zone, walk it back.'
                ),
                reference='Around 80% easy; a Z3 share above 25% flags drift.',
                source='Seiler 2010, Int J Sports Physiol Perform 5(3):276-91.',
            )
        ),
        _t(
            Term(
                key='pacing',
                name='Pacing',
                unit=None,
                short=(
                    'Whether the second half was faster (negative), matched '
                    '(even) or slower (positive) than the first.'
                ),
                definition=(
                    'A split of the run by elapsed time comparing the two '
                    'halves’ speeds. Negative splits indicate controlled '
                    'starts; a persistent positive-split habit on easy runs '
                    'usually means starting too fast.'
                ),
                direction='target',
                improve=(
                    'Pacing is a habit and the fix is mechanical: start the first '
                    'kilometre slower than feels right and let the pace come to you. '
                    'Aim for even or slightly negative on a steady run; positive splits '
                    'inside an interval session mean the first reps were too fast.'
                ),
                reference='Negative or even on a steady run.',
                source='Abbiss & Laursen 2008, Sports Med 38(3):239-52.',
            )
        ),
        _t(
            Term(
                key='critical_speed',
                name='Critical speed (CS)',
                unit='m/s',
                short=(
                    'The fastest speed you could in principle hold aerobically, '
                    'fitted from your best short efforts.'
                ),
                definition=(
                    'The asymptote of the distance–time relationship: the '
                    'highest speed sustainable without drawing down the finite '
                    'work capacity above it. Fitted here from your best efforts '
                    'between 2 and 20 minutes, so it is only as good as those '
                    'efforts were maximal.'
                ),
                direction='higher',
                improve=(
                    'Critical speed answers to threshold work — sustained blocks and '
                    'cruise intervals at T pace — layered on aerobic volume. It also '
                    'only reads correctly when the efforts it is fitted from were '
                    'genuinely maximal, so an occasional hard time trial keeps the '
                    'estimate honest.'
                ),
                reference='Roughly the pace you could hold for 30–40 minutes.',
                source='Jones et al. 2010, Med Sci Sports Exerc 42(10):1876-90.',
            )
        ),
        _t(
            Term(
                key='d_prime',
                name="D' (anaerobic work capacity)",
                unit='m',
                short=(
                    'The finite distance available above critical speed. A '
                    'negative fit means the efforts were not maximal.'
                ),
                definition=(
                    'The intercept of the same fit: how far you can run above '
                    'critical speed before the reserve is spent. A large D′ '
                    'relative to CS points to a speed bias, a small one to an '
                    'endurance bias. A negative intercept is not a small D′ — '
                    'it means the fitted efforts were submaximal and the split '
                    'cannot be read at all.'
                ),
                direction='higher',
                improve=(
                    'D′ answers to short fast work: repetitions at R pace, hill sprints '
                    'and short intervals with full recovery. It is the smaller lever '
                    'for distance running — beyond about ten minutes of racing, '
                    'critical speed is what decides the result.'
                ),
                reference=None,
                source='Jones et al. 2010.',
            )
        ),
        _t(
            Term(
                key='perm_importance',
                name='Permutation importance',
                unit=None,
                short=(
                    'How much prediction quality drops when one feature is '
                    'shuffled. Association, never cause.'
                ),
                definition=(
                    'A feature is randomly shuffled and the model re-scored; the '
                    'loss in accuracy is its importance. Unlike a raw '
                    'coefficient it is not fooled by feature scale, but with '
                    'correlated wellness features it still spreads credit '
                    'arbitrarily between them. Predictive, not causal.'
                ),
                direction='neither',
                improve=(
                    'Nothing here is trainable: it is a property of the model, not of '
                    'you. Treat a high-ranking feature as worth a deliberate experiment '
                    '— hold it steady for a fortnight and watch the index — never as a '
                    'proven cause.'
                ),
                reference=None,
                source='Breiman 2001, Mach Learn 45(1):5-32.',
            )
        ),
        _t(
            Term(
                key='percentile',
                name='Percentile',
                unit=None,
                short=(
                    'The share of the reference population you are above. 50 is '
                    'the median of that group.'
                ),
                definition=(
                    'Where your value falls in a published reference '
                    'distribution for your age band and sex. A 70th percentile '
                    'VDOT means 70% of that reference group measured lower. It '
                    'says nothing about whether the number is improving — that '
                    'is what the trend charts are for.'
                ),
                direction='neither',
                improve=(
                    'A percentile is a position, not a training target. It moves when '
                    'the underlying metric moves, and which way counts as better '
                    'differs by metric, so each comparison states its own direction.'
                ),
                reference=None,
                source='See each comparison’s own cited reference study.',
            )
        ),
    ]
)


def term(key: str) -> Term | None:
    """Look up a term by key.

    Args:
        key: The term key, e.g. ``'acwr'``.

    Returns:
        The ``Term``, or ``None`` if the key is not in the glossary.
    """
    return TERMS.get(key)


def short(key: str) -> str:
    """Return the one-line gloss for a term, or an empty string if unknown.

    Args:
        key: The term key.

    Returns:
        Hover-length explanation text.
    """
    found = TERMS.get(key)
    return found.short if found else ''


_DIRECTION_PHRASES = {
    'higher': 'higher is better',
    'lower': 'lower is better',
    'target': 'aim for the range, not the extreme',
    'neither': 'no better direction',
}

_IMPROVE_LABELS = {
    'higher': 'How to raise it',
    'lower': 'How to bring it down',
    'target': 'How to keep it in range',
    'neither': 'How to read it',
}


def direction_phrase(direction: str | None) -> str:
    """Render a ``direction`` value as the phrase the report prints.

    Args:
        direction: ``'higher'``, ``'lower'``, ``'target'`` or ``'neither'``.
            Also accepts the ``Norm.better`` vocabulary, which is a subset.

    Returns:
        Lower-case phrase, e.g. ``'higher is better'``. Unknown values fall
        back to the no-direction phrase rather than claiming one.
    """
    return _DIRECTION_PHRASES.get(direction or '', _DIRECTION_PHRASES['neither'])


def improve_label(direction: str | None) -> str:
    """Heading for a term's ``improve`` text, matched to its direction.

    Args:
        direction: The term's ``direction``.

    Returns:
        A heading such as ``'How to raise it'``; a metric with no better
        direction gets ``'How to read it'``, because there is nothing to chase.
    """
    return _IMPROVE_LABELS.get(direction or '', _IMPROVE_LABELS['neither'])


def entries() -> list[Term]:
    """Return every term, alphabetically by display name.

    Returns:
        The glossary in render order.
    """
    return sorted(TERMS.values(), key=lambda t: t.name.lower())
