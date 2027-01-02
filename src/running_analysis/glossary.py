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
                    'and a VDOT rarely match exactly. This is the best you have '
                    'ever run; your training paces come from your fitness now.'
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
                    'resting rates. Once you enter a tested threshold heart '
                    'rate, zones are cut from that instead: Z2 then ends at 89% '
                    'of it and Z4 at 100% (Friel).'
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
                    'Daniels training paces at your current fitness: Easy, Marathon, '
                    'Threshold, Interval, Repetition.'
                ),
                definition=(
                    'Five training paces derived from your current fitness, read '
                    'off your recent runs rather than your best ever, each with a '
                    'physiological purpose: E builds aerobic base, M is race '
                    'rehearsal, T sits at the lactate threshold, I develops '
                    'VO2max, R is neuromuscular speed. E is then slowed, where '
                    'needed, to the pace that usually keeps your own heart rate '
                    'easy. They are flat-ground '
                    'targets for your usual weather — on hills or in unusual '
                    'heat, run the effort rather than the number.'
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
                key='race_prediction',
                name='Predicted race time',
                unit=None,
                short=(
                    'What four published models, taken together, say you would '
                    'run on the day off your current fitness.'
                ),
                definition=(
                    'The finish time your fitness implies, combined from '
                    'Daniels’ VDOT tables, a Riegel extrapolation off your own '
                    'best efforts, a critical-speed fit where the distance is '
                    'short enough for one, and — for the marathon — Tanda’s '
                    'regression on training volume and pace. It assumes a flat '
                    'course in temperate conditions and a day when everything '
                    'goes right. Read the range, not the middle number.'
                ),
                direction='lower',
                improve=(
                    'It answers to the same things fitness does: consistent '
                    'weekly volume first, then roughly 20-40 minutes a week at '
                    'threshold. For anything from the half marathon up, the '
                    'weekly kilometres matter more than the hard sessions do — '
                    'the models that know your volume predict long races far '
                    'better than the ones that do not.'
                ),
                improve_source=(
                    'Vickers & Vertosick 2016, BMC Sports Sci Med Rehabil 8:26; '
                    'Tanda 2011, J Sports Sci Med 10(3):522-530.'
                ),
                reference=None,
                source=(
                    'Daniels & Gilbert 1979, Oxygen Power; Riegel 1981, '
                    'American Scientist 69(3):285-290.'
                ),
            )
        ),
        _t(
            Term(
                key='projection_band',
                name='Projection range',
                unit=None,
                short=(
                    'The spread the prediction could plausibly land in. It '
                    'widens the further out the race is.'
                ),
                definition=(
                    'An 80% interval built from three separate uncertainties: '
                    'how precisely your own history pins down your current '
                    'fitness, how far ahead the race is, and how much the '
                    'prediction models disagree by more than their own error '
                    'bars account for. Each is counted once and they are '
                    'combined in quadrature, because they are independent and '
                    'will not all land the same way at once. A wide band is '
                    'not a failure of the report — it is the honest width of '
                    'what training data can tell you about a race you have '
                    'not run.'
                ),
                direction='neither',
                improve=(
                    'There is nothing to chase here; the band is a description '
                    'of uncertainty, not a performance. It narrows on its own '
                    'as the race approaches, and narrows faster if you record '
                    'a genuinely maximal effort, which gives every model a '
                    'firmer anchor than easy running can.'
                ),
                reference=None,
                source='This report; see the race-prediction design spec.',
            )
        ),
        _t(
            Term(
                key='goal_probability',
                name='Chance of hitting your goal',
                unit='%',
                short=(
                    'How much of the projected range falls inside your target '
                    'time.'
                ),
                definition=(
                    'The share of the projection that lands at or inside your '
                    'goal. It is a statement about this training block, not '
                    'about you: it moves when the plan moves. Below about 15% '
                    'the report stops treating the target as a stretch and '
                    'checks whether the fitness it needs is gainable at all in '
                    'the weeks available.'
                ),
                direction='higher',
                improve=(
                    'Three levers, in the order they actually work: give the '
                    'block more weeks, raise weekly volume as far as the 10% '
                    'rule allows, and protect the training you have planned '
                    'from interruptions. A goal that needs more fitness per '
                    'week than training can deliver does not answer to any of '
                    'them — it answers to picking a later race.'
                ),
                reference=(
                    'At or above 0.75 the report calls a goal likely; 0.40-0.75 '
                    'a realistic stretch; 0.15-0.40 ambitious; below that, '
                    'unlikely on this trajectory.'
                ),
                source='This report; see the race-prediction design spec.',
            )
        ),
        _t(
            Term(
                key='riegel_exponent',
                name='Fatigue exponent',
                unit=None,
                short=(
                    'How much you slow as races get longer. Around 1.06 is '
                    'typical; lower means you hold pace better.'
                ),
                definition=(
                    'The power in Riegel’s rule that a race twice as long takes '
                    'a bit more than twice as long. Fitted from your own best '
                    'efforts where there are enough of them, and shrunk toward '
                    'the published average where there are not. Around 1.04 '
                    'shows an endurance bias and high mileage; around 1.12 '
                    'shows a speed bias and low mileage.'
                ),
                direction='lower',
                improve=(
                    'It comes down with weekly volume and long runs, which is '
                    'the same thing as saying endurance is what stops you '
                    'fading over distance. It is slow to move and it is partly '
                    'constitutional, so treat a change over one block as noise.'
                ),
                improve_source=(
                    'Vickers & Vertosick 2016, BMC Sports Sci Med Rehabil 8:26.'
                ),
                reference=(
                    '1.04 (elite) to 1.12 (low mileage); 1.06 is the population '
                    'average.'
                ),
                source='Riegel 1981, American Scientist 69(3):285-290.',
            )
        ),
        _t(
            Term(
                key='endurance_index',
                name='Endurance index',
                unit='%MAS per e-fold',
                short=(
                    'How much speed you lose each time the effort gets e times '
                    'longer. Nearer zero is more endurance.'
                ),
                definition=(
                    'The slope of your own sustainable speed against the '
                    'logarithm of duration, fitted to your best efforts of ten '
                    'minutes and up. It is the thing a VDOT calculator cannot '
                    'know: two runners with the same five-minute speed can be '
                    'minutes apart over a half marathon because one fades '
                    'twice as fast as the other. A steeper index is why your '
                    'racing may be closer to your hard training than the '
                    'tables expect.'
                ),
                direction='higher',
                improve=(
                    'It responds to the volume and the long run rather than to '
                    'speed work — the same training that lifts the fraction of '
                    'your maximum you can hold at threshold, which it '
                    'correlates with at r = 0.85. It moves over blocks, not '
                    'weeks.'
                ),
                improve_source=(
                    'Peronnet, Thibault, Rhodes & McKenzie 1987, Med Sci '
                    'Sports Exerc 19(6):610-615.'
                ),
                reference=(
                    '-4.07 to -9.96 across 18 male marathon runners; '
                    '-6.40 ± 1.50 is the average.'
                ),
                source=(
                    'Peronnet & Thibault 1989, J Appl Physiol 67(1):453-465; '
                    'range from Peronnet et al. 1987, Med Sci Sports Exerc '
                    '19(6):610-615.'
                ),
            )
        ),
        _t(
            Term(
                key='durability',
                name='Durability',
                unit='% of race pace',
                short=(
                    'How well you hold together late in a long effort, read '
                    'off the decoupling in your own long runs.'
                ),
                definition=(
                    'The determinants of endurance are not fixed during a '
                    'race: after two hours of running, measured VO₂peak falls '
                    'about 7%, threshold speed about 7% and economy worsens '
                    'about 6% — but the individual range is 0 to 16%. This '
                    'report reads your own place in that range from the '
                    'heart-rate decoupling of your long runs and prices the '
                    'difference from typical into the predicted time. It is a '
                    'difference, not the whole decline: the race-fitted models '
                    'already contain the typical one.'
                ),
                direction='lower',
                improve=(
                    'Long runs, and weekly volume behind them, are what move '
                    'it; so does practising fuelling, because part of the late '
                    'decline is substrate rather than fitness. Judge it on the '
                    'median of several long runs, never on one hot day.'
                ),
                improve_source=(
                    'Jones 2024, J Physiol 602(17):4113-4128.'
                ),
                reference=(
                    'Long-run decoupling under 5% is good; the published '
                    'two-hour decline is 0-16% between athletes.'
                ),
                source=(
                    'Zanini, Folland & Blagrove 2025, Scand J Med Sci Sports '
                    '35(5):e70076; Nuuttila et al. 2024, Eur J Appl Physiol '
                    '125(3):697-705; Jones 2024, J Physiol 602(17):4113-4128.'
                ),
            )
        ),
        _t(
            Term(
                key='race_readiness',
                name='Race readiness',
                unit='% of race pace',
                short=(
                    'Whether your weekly volume and longest run support the '
                    'distance, independently of how fast you are.'
                ),
                definition=(
                    'Training volume predicts race time over and above any '
                    'pace-based model — adding weekly mileage to Riegel cut '
                    'the squared prediction error by 40% across 2,303 runners. '
                    'Under 40 km a week, or a longest run under 60% of the '
                    'race, each carries a penalty here, scaled by how far '
                    'short it falls. Below about an hour of racing there is no '
                    'penalty at all: a 10k is limited by what you can hold, '
                    'not by how far you have run.'
                ),
                direction='lower',
                improve=(
                    'Only one thing moves it: more weeks at more volume, with '
                    'a long run that grows toward the distance. It is the '
                    'slowest of the adjustments to change and the most '
                    'reliable once changed.'
                ),
                improve_source=(
                    'van Poppel et al., training volume and longest endurance '
                    'run vs (half-)marathon performance, PMC7496388.'
                ),
                reference=(
                    'Under 40 km/week, or a longest run under 25 km for a '
                    'marathon, is associated with a slower finish.'
                ),
                source=(
                    'Vickers & Vertosick 2016, BMC Sports Sci Med Rehabil '
                    '8:26; van Poppel et al., PMC7496388.'
                ),
            )
        ),
        _t(
            Term(
                key='vdot_trajectory',
                name='Projected fitness',
                unit='ml/kg/min',
                short=(
                    'Where your VDOT is heading week by week if you run the '
                    'plan as written.'
                ),
                definition=(
                    'Your fitness rolled forward over the training the plan '
                    'prescribes, using a model fitted to how your own fitness '
                    'has responded to load so far. It is a projection of this '
                    'plan: change the plan and the line changes. Where the '
                    'model could not be fitted well enough to trust, the '
                    'report falls back to a damped version of your recent '
                    'trend and says so.'
                ),
                direction='higher',
                improve=(
                    'Weekly volume moves it more than intensity does, and '
                    'consistency moves it more than either. The curve flattens '
                    'as it rises — the first weeks of a block buy more than the '
                    'last ones, which is why a longer block beats a harder one.'
                ),
                improve_source='Daniels 2013, Daniels’ Running Formula, 3rd ed.',
                reference=None,
                source=(
                    'Banister impulse-response; Busso 2003, Med Sci Sports '
                    'Exerc 35(7):1188-95.'
                ),
            )
        ),
        _t(
            Term(
                key='training_phase',
                name='Training phase',
                unit=None,
                short=(
                    'Which job a week is doing: base, build, peak or taper.'
                ),
                definition=(
                    'Blocks are built backwards from race day. Base lays down '
                    'aerobic volume with the hard running kept light; build '
                    'raises volume toward its ceiling; peak holds the highest '
                    'volume and makes the quality race-specific; taper cuts '
                    'volume sharply while leaving the hard running alone.'
                ),
                direction='neither',
                improve=(
                    'A phase is a job, not a score — there is nothing to '
                    'improve. What matters is running the week you are in '
                    'rather than the week you wish you were in: base weeks run '
                    'too hard cost the build, and peak weeks run too easy waste '
                    'it.'
                ),
                improve_source='Daniels 2013, Daniels’ Running Formula, 3rd ed.',
                reference=None,
                source='Daniels 2013, Daniels’ Running Formula, 3rd ed.',
            )
        ),
        _t(
            Term(
                key='taper',
                name='Taper',
                unit=None,
                short=(
                    'The last two weeks, with volume cut roughly in half and '
                    'the hard running kept.'
                ),
                definition=(
                    'Fatigue clears in about a week; fitness takes six. Cutting '
                    'volume for a fortnight therefore sheds the tiredness while '
                    'leaving almost all of the fitness, which is why races are '
                    'run faster off a taper than off full training. The '
                    'best-supported version cuts volume by 41-60% and changes '
                    'neither the intensity nor the number of runs.'
                ),
                direction='neither',
                improve=(
                    'This is a dose, not a target: more is not better, and a '
                    'taper that also drops the hard sessions leaves an athlete '
                    'flat rather than sharp. Keep the fast running and take the '
                    'kilometres out of the easy days.'
                ),
                reference=(
                    'Two weeks, volume down 41-60%, intensity and frequency '
                    'unchanged.'
                ),
                source='Bosquet et al. 2007, Med Sci Sports Exerc 39(8):1358-65.',
            )
        ),
        _t(
            Term(
                key='detraining',
                name='Detraining',
                unit='%',
                short=(
                    'Fitness lost while you are not running. Roughly 4-7% of '
                    'VO2max over two to three weeks off.'
                ),
                definition=(
                    'Time off costs fitness in two stages: blood plasma volume '
                    'falls in the first fortnight and takes most of the early '
                    'loss with it, then a slower decline follows as the muscles '
                    'extract less oxygen. The first stage comes back quickly on '
                    'return; the second does not.'
                ),
                direction='lower',
                improve=(
                    'Any running at all during a break costs far less than '
                    'stopping entirely — a couple of short easy runs a week '
                    'holds most of it. If the time off is fixed, taking it '
                    'early in a block costs less than taking it near the race, '
                    'because there are weeks left to rebuild.'
                ),
                improve_source='Mujika & Padilla 2000, Sports Med 30(3):145-54.',
                reference=(
                    'About 4-7% of VO2max over two to three weeks of complete rest.'
                ),
                source=(
                    'Mujika & Padilla 2000, Sports Med 30(2):79-87 and '
                    '30(3):145-54.'
                ),
            )
        ),
        _t(
            Term(
                key='mean_maximal_pace',
                name='Best effort curve',
                unit=None,
                short=(
                    'Your fastest stretch of running at each duration, found '
                    'inside your runs rather than across whole ones.'
                ),
                definition=(
                    'The quickest one minute, five minutes, twenty minutes and '
                    'so on that appear anywhere in your recorded runs. A '
                    'session of repetitions holds several near-maximal efforts '
                    'that vanish when the run is averaged as a whole, so this '
                    'is where the race predictions find something maximal to '
                    'work from. Efforts are only treated as maximal if the '
                    'heart rate says they were.'
                ),
                direction='higher',
                improve=(
                    'The short end moves with intervals and the long end with '
                    'sustained threshold running and long runs — but the curve '
                    'only records what you have actually done, so it improves '
                    'when you race or time-trial, not merely when you get '
                    'fitter.'
                ),
                improve_source='Daniels 2013, Daniels’ Running Formula, 3rd ed.',
                reference=None,
                source='This report; see the race-prediction design spec.',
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

        _t(
            Term(
                key='hr_at_pace',
                name='Heart rate at pace',
                unit='bpm',
                short=(
                    'Heart rate on steady, flat minutes at a given pace, moved to '
                    'your usual conditions. Lower means fitter.'
                ),
                definition=(
                    'Each steady, flat minute after the first ten of a run, '
                    'grouped by pace. Time into the run, a raised morning heart '
                    'rate, a heavy week and the other conditions that measurably '
                    'move your heart rate are fitted and taken out, so two '
                    'periods are compared as if run on the same kind of day. '
                    'Only conditions that predicted heart rate in runs the fit '
                    'had not seen are adjusted for.'
                ),
                direction='lower',
                improve=(
                    'It falls as aerobic fitness rises — blood volume and the '
                    'heart’s stroke volume grow with consistent easy volume — so '
                    'it answers to weeks of steady running, not to any one '
                    'session. A fatigued block can raise or lower it for a while.'
                ),
                improve_source='Seiler 2010, Int J Sports Physiol Perform 5(3):276-91.',
                reference=None,
                source='This report; see the progress design spec (2026-12-19).',
            )
        ),
        _t(
            Term(
                key='cadence',
                name='Cadence',
                unit='steps/min',
                short='Steps per minute, both feet counted.',
                definition=(
                    'How many steps you take each minute. At a fixed pace it is '
                    'tied to stride length — pace is stride times cadence — so '
                    'a higher cadence at the same pace means a shorter stride.'
                ),
                direction='neither',
                improve=(
                    'There is no ideal number. Raising step rate 5-10% at the '
                    'same pace reduces the load on the hip and knee, which can '
                    'help an injury-prone runner, but it is not a fitness gain.'
                ),
                improve_source=(
                    'Heiderscheit et al. 2011, Med Sci Sports Exerc 43(2):296-302.'
                ),
                reference=None,
                source='Heiderscheit et al. 2011, Med Sci Sports Exerc 43(2):296-302.',
            )
        ),
        _t(
            Term(
                key='stride_length',
                name='Stride length',
                unit='cm',
                short='Distance covered per step: speed divided by cadence.',
                definition=(
                    'How far each step carries you, worked out from speed and '
                    'cadence (the same way the watch does). It grows as you run '
                    'faster, and how much of a speed-up comes from it rather '
                    'than from quicker steps is shown alongside.'
                ),
                direction='neither',
                improve=(
                    'Not something to chase directly: overstriding raises braking '
                    'forces. It lengthens on its own as strength and speed '
                    'improve.'
                ),
                improve_source=(
                    'Heiderscheit et al. 2011, Med Sci Sports Exerc 43(2):296-302.'
                ),
                reference=None,
                source='This report; see the progress design spec (2026-12-19).',
            )
        ),
        _t(
            Term(
                key='ground_contact',
                name='Ground contact time',
                unit='ms',
                short='How long each foot stays on the ground per step.',
                definition=(
                    'Milliseconds each foot spends on the ground, measured by the '
                    'watch. It shortens as you run faster, so it is only '
                    'compared at matched paces here.'
                ),
                direction='neither',
                improve=(
                    'Shorter contact at the same pace usually comes with stiffer, '
                    'springier running from strength and plyometric work, but '
                    'its link to economy varies between runners.'
                ),
                improve_source='Moore 2016, Sports Med 46(6):793-807.',
                reference=None,
                source='Moore 2016, Sports Med 46(6):793-807.',
            )
        ),
        _t(
            Term(
                key='vertical_oscillation',
                name='Vertical oscillation',
                unit='cm',
                short='How far you bounce up and down with each step.',
                definition=(
                    'The height of the bounce in each step, measured by the '
                    'watch. Some bounce is how running works; a lot of it is '
                    'energy spent going up rather than forward.'
                ),
                direction='neither',
                improve=(
                    'Less bounce at the same pace tends to go with better '
                    'economy, but the evidence is mixed and there is no target '
                    'value.'
                ),
                improve_source='Moore 2016, Sports Med 46(6):793-807.',
                reference=None,
                source='Moore 2016, Sports Med 46(6):793-807.',
            )
        ),
        _t(
            Term(
                key='training_volume',
                name='Training volume',
                unit='km',
                short=(
                    'How much you ran: weekly distance, runs per week and the '
                    'longest run.'
                ),
                definition=(
                    'Distance per week averaged over eight weeks, how many runs '
                    'that took, and the longest single run. It is the dose of '
                    'training, not a result.'
                ),
                direction='neither',
                improve=(
                    'More is not better on its own. Volume builds aerobic fitness '
                    'when it rises gradually — new highs of no more than about '
                    '10% — and the result shows in heart rate at pace, not here.'
                ),
                improve_source=(
                    'Nielsen et al. 2014, J Orthop Sports Phys Ther 44(10):739-747.'
                ),
                reference=None,
                source='This report; see the progress design spec (2026-12-19).',
            )
        ),
        _t(
            Term(
                key='garmin_vo2max',
                name='Garmin VO2max',
                unit='ml/kg/min',
                short=(
                    'Garmin’s own VO2max estimate, shown beside this app’s numbers, '
                    'never blended in.'
                ),
                definition=(
                    'The watch’s estimate of maximal oxygen uptake, from pace and '
                    'heart rate by Garmin’s own undisclosed method. It is shown '
                    'as a second opinion; none of this app’s numbers are built '
                    'from it.'
                ),
                direction='higher',
                improve=(
                    'It rises with the same things as any aerobic fitness '
                    'measure: consistent volume and some hard running. It moves '
                    'in whole numbers, so small changes do not register.'
                ),
                improve_source='Seiler 2010, Int J Sports Physiol Perform 5(3):276-91.',
                reference=None,
                source='Garmin Connect export (vo2max field).',
            )
        ),
        _t(
            Term(
                key='best_effort',
                name='Best time',
                unit=None,
                short=(
                    'Your fastest stretch over a distance, found anywhere inside a run.'
                ),
                definition=(
                    'The quickest 1 km, 5 km, 10 km or half marathon covered '
                    'anywhere in a run, so the 5 km inside a 10 km tempo counts. '
                    'Heart rate decides whether it was all-out; one that was not '
                    'says little about fitness.'
                ),
                direction='lower',
                improve=(
                    'It only changes when you run that distance hard. A slower '
                    'best in a period with no hard effort is not lost fitness.'
                ),
                reference=None,
                source='This report; see the progress design spec (2026-12-19).',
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
