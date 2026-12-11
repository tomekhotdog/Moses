"""Registry of implemented Commandment instances.

``ALL_COMMANDMENTS`` holds one instance per implemented rule. Rules not present
here are filled in by the engine as ``not_measured`` placeholders.

``PREVIEW_COMMANDMENTS`` holds the rules minted for Score v3. They only detect:
the Tablets judge them, and the v2 engine, its Weights and its reports never
see them.
"""

from __future__ import annotations

from .c01_deep_modules import DeepModules
from .c02_loose_coupling import LooseCoupling
from .c03_pass_through import PassThrough
from .c04_layers import Layers
from .c05_pull_complexity_down import PullComplexityDown
from .c06_define_errors_out import DefineErrorsOut
from .c07_code_hygiene import CodeHygiene
from .c08_dependency_architecture import DependencyArchitecture
from .c09_meaningful_names import MeaningfulNames
from .c10_one_name_per_concept import OneNamePerConcept
from .c11_small_functions import SmallFunctions
from .c12_cognitive_complexity import LowCognitiveComplexity
from .c13_few_parameters import FewParameters
from .c14_shallow_nesting import ShallowNesting
from .c15_command_query import CommandQuery
from .c16_dry import DRY
from .c17_commented_out_code import NoCommentedOutCode
from .c18_empty_catch import NoEmptyCatch
from .c20_mutation import MutationKillRate
from .c21_cohesive_classes import CohesiveClasses
from .c22_law_of_demeter import LawOfDemeter
from .c23_narrow_scope import NarrowScope
from .c24_immutability import Immutability
from .c25_magic_numbers import NoMagicNumbers
from .c26_test_health import TestHealth
from .c27_data_over_primitives import DataOverPrimitives
from .c28_program_to_interfaces import ProgramToInterfaces
from .c29_composition import Composition
from .c30_pattern_parsimony import PatternParsimony
from .c31_class_complexity import ClassComplexity
from .c32_defensive_noise import DefensiveNoise
from .c33_dead_code import DeadCode
from .c34_comments import CommentsEarnTheirPlace

ALL_COMMANDMENTS: list = [
    DeepModules(),
    LooseCoupling(),
    PassThrough(),
    Layers(),
    PullComplexityDown(),
    DefineErrorsOut(),
    CodeHygiene(),
    DependencyArchitecture(),
    MeaningfulNames(),
    OneNamePerConcept(),
    SmallFunctions(),
    LowCognitiveComplexity(),
    FewParameters(),
    ShallowNesting(),
    CommandQuery(),
    DRY(),
    NoCommentedOutCode(),
    NoEmptyCatch(),
    MutationKillRate(),
    CohesiveClasses(),
    LawOfDemeter(),
    NarrowScope(),
    Immutability(),
    NoMagicNumbers(),
    TestHealth(),
    DataOverPrimitives(),
    ProgramToInterfaces(),
    Composition(),
    PatternParsimony(),
    ClassComplexity(),
]


PREVIEW_COMMANDMENTS: list = [
    DefensiveNoise(),
    DeadCode(),
    CommentsEarnTheirPlace(),
]


def default_rule_configs() -> dict:
    """Map each implemented rule number to a fresh default RuleConfig instance."""
    return {cmd.number: cmd.RuleConfig() for cmd in ALL_COMMANDMENTS}
