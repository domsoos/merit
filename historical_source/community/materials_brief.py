"""Put the scientist's novelty priorities in actual native generation prompts."""
import json
from contracts import NOVELTY_POLICY


def native_request(helper, question, evidence):
    brief = (question + '\n\nMATERIALS NOVELTY PRIORITIES, in descending order:\n'
             '1. A previously unreported material, without prior experimental or computational characterization.\n'
             '2. A known material proposed for a new application.\n'
             '3. An experimentally characterized material with no prior computational study.\n'
             'Preserve the scientist question and its material, numerical and directional constraints. '
             'Use relevant mechanisms and analogues to motivate new candidates. State composition, '
             'structure/phase, proposed application, mechanism and a decisive falsification test. '
             'These are novelty TARGETS; no prior-art search has yet established them. Never claim '
             'that a proposed material exists, meets the desired properties, or has been validated '
             'by experiments or simulations. Cite only records in the supplied frozen evidence.')
    result = helper.native_request(brief, evidence)
    result['metadata'].update(scientist_question=question, novelty_policy=NOVELTY_POLICY)
    return result
