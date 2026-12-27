import json
import shutil
import tempfile
from io import StringIO
from pathlib import Path
from typing import Any
from unittest import mock

from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase

from catalog import build as catalog
from core.tests import factories as f
from home.choices import Pokeball
from home.models import HOME_ORIGIN_VERSIONS, HOME_TRANSFER_VERSIONS
from pokedex.models import (
    EvolutionMethod,
    HeldItem,
    Move,
    MoveMachine,
    PokemonAbility,
    PokemonMoveLearn,
    PokemonSpecies,
    PokemonSpeciesDexEntry,
    VersionGroup,
)


class CatalogTests(TestCase):
    """Pacote do catálogo (``build_catalog`` e ``exportcatalog``)."""

    @classmethod
    def setUpTestData(cls):
        sv = f.make_version_group(
            name="scarlet-violet",
            generation="generation-ix",
            versions=["scarlet"],
            pokedexes=["paldea", "kitakami"],
            order=25,
        )
        f.make_version(name="scarlet", version_group=sv)
        f.make_version(name="yellow")
        # Grupo da DLC: marca a pokédex dela; não recebe do HOME.
        f.make_version_group(
            name="the-teal-mask",
            versions=["the-teal-mask-scarlet"],
            pokedexes=["kitakami"],
            order=26,
        )
        bdsp = f.make_version_group(
            name="brilliant-diamond-shining-pearl",
            versions=["brilliant-diamond"],
            pokedexes=["original-sinnoh"],
            order=23,
        )
        f.make_version(name="brilliant-diamond", version_group=bdsp)
        cls.bulba_species, cls.bulba, cls.bulba_form = f.make_full_pokemon(
            "bulbasaur", 1, types=("grass", "poison"), national_dex=1
        )
        cls.bulba.abilities.add(
            PokemonAbility.objects.create(slot=3, ability="chlorophyll", is_hidden=True)
        )
        for stat, value in (("speed", 45), ("hp", 45), ("attack", 49)):
            f.make_stat(cls.bulba, stat, value)
        ivy_species, _, cls.ivy_form = f.make_full_pokemon("ivysaur", 2, national_dex=2)
        ivy_species.evolves_from_species = cls.bulba_species
        ivy_species.save()
        for species, dex, number in (
            (cls.bulba_species, "paldea", 9),
            (ivy_species, "kitakami", 3),
            (ivy_species, "paldea", 10),
            (ivy_species, "original-sinnoh", 1),
        ):
            species.pokedex_numbers.add(
                PokemonSpeciesDexEntry.objects.create(entry_number=number, pokedex=dex)
            )
        # Forma só de batalha: fica fora do dex padrão.
        cls.battle = f.make_form(
            cls.bulba,
            name="bulbasaur-battle",
            pokeapi_id=10001,
            is_default=False,
            is_battle_only=True,
            version_group=sv,
        )

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.locks = self.tmp / "locks.json"
        self.write_locks(["ivysaur", "bulbasaur"])
        patcher = mock.patch.object(catalog, "SHINY_LOCKS_FILE", self.locks)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.exclusives = self.tmp / "exclusives.json"
        self.write_exclusives("scarlet", "the-teal-mask", ["ivysaur"])
        patcher = mock.patch.object(catalog, "VERSION_EXCLUSIVES_FILE", self.exclusives)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.encounters = self.tmp / "encounters.json"
        self.write_encounters(["bulbasaur"])
        patcher = mock.patch.object(catalog, "SPECIAL_ENCOUNTERS_FILE", self.encounters)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.game_forms = self.tmp / "regional.json"
        self.write_game_data(self.game_forms, "games", "versionGroup", "scarlet-violet")
        patcher = mock.patch.object(catalog, "REGIONAL_FORMS_FILE", self.game_forms)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.home_eggs = self.tmp / "home_eggs.json"
        self.write_game_data(
            self.home_eggs, "games", "versionGroup", "scarlet-violet", []
        )
        patcher = mock.patch.object(catalog, "HOME_EGGS_FILE", self.home_eggs)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.alphas = self.tmp / "alphas.json"
        self.write_game_data(self.alphas, "games", "versionGroup", "scarlet-violet")
        patcher = mock.patch.object(catalog, "ALPHA_FORMS_FILE", self.alphas)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.game_locks = self.tmp / "game_locks.json"
        self.write_game_data(self.game_locks, "locks", "version", "scarlet")
        patcher = mock.patch.object(catalog, "GAME_SHINY_LOCKS_FILE", self.game_locks)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.origin_balls = self.tmp / "origin_balls.json"
        self.write_origin_balls(self.origin_game(["scarlet-violet"]))
        patcher = mock.patch.object(catalog, "ORIGIN_BALLS_FILE", self.origin_balls)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.unique = self.tmp / "unique.json"
        self.write_game_data(self.unique, "encounters", "version", "scarlet")
        patcher = mock.patch.object(catalog, "UNIQUE_ENCOUNTERS_FILE", self.unique)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.cutoffs = self.tmp / "cutoffs.json"
        self.write_cutoffs()
        patcher = mock.patch.object(catalog, "HOME_CUTOFFS_FILE", self.cutoffs)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.methods = self.tmp / "methods.json"
        self.write_methods()
        patcher = mock.patch.object(catalog, "SHINY_METHODS_FILE", self.methods)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.evolutions = self.tmp / "evolutions.json"
        self.write_evolutions([("bulbasaur", "ivysaur")])
        patcher = mock.patch.object(
            catalog, "REGIONAL_EVOLUTIONS_FILE", self.evolutions
        )
        patcher.start()
        self.addCleanup(patcher.stop)
        self.form_changes = self.tmp / "form_changes.json"
        self.write_form_changes([])
        patcher = mock.patch.object(catalog, "FORM_CHANGES_FILE", self.form_changes)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.evolution_methods = self.tmp / "evolution_methods.json"
        self.write_evolution_methods()
        patcher = mock.patch.object(
            catalog, "EVOLUTION_METHODS_FILE", self.evolution_methods
        )
        patcher.start()
        self.addCleanup(patcher.stop)
        self.odds = self.tmp / "odds.json"
        self.write_odds()
        patcher = mock.patch.object(catalog, "SHINY_ODDS_FILE", self.odds)
        patcher.start()
        self.addCleanup(patcher.stop)

    def write_origin_balls(self, *games):
        self.origin_balls.write_text(
            json.dumps({"sources": [], "notes": [], "games": list(games)})
        )

    @staticmethod
    def origin_game(groups, capture=("poke-ball",), egg=(), gift=(), doubt=()):
        return {
            "versionGroups": list(groups),
            "capture": list(capture),
            "egg": list(egg),
            "gift": list(gift),
            "doubt": list(doubt),
        }

    def write_cutoffs(self, *cutoffs):
        self.cutoffs.write_text(
            json.dumps({"sources": [], "notes": [], "cutoffs": list(cutoffs)})
        )

    def write_methods(self, *methods):
        methods = methods or (
            {
                "id": "sr",
                "label": {"en": "Soft reset", "pt-BR": "Soft reset"},
                "units": ["resets", "hours"],
                "versions": ["scarlet"],
            },
        )
        self.methods.write_text(
            json.dumps({"sources": [], "notes": [], "methods": list(methods)})
        )

    SR_ODDS = {
        "method": "sr",
        "versions": ["scarlet"],
        "kind": "rolls",
        "base": 4096,
        "rolls": 1,
        "charm": 2,
        "modifiers": [],
        "charmExceptForms": ["ivysaur"],
        "note": {"en": "Note.", "pt-BR": "Nota."},
        "sources": ["https://exemplo"],
    }

    def write_odds(self, *rules):
        rules = rules or (self.SR_ODDS,)
        self.odds.write_text(
            json.dumps({"sources": [], "notes": [], "rules": list(rules)})
        )

    def write_evolutions(self, edges, alone=()):
        self.evolutions.write_text(
            json.dumps(
                {
                    "sources": [],
                    "notes": [],
                    "evolutions": [{"from": a, "to": b} for a, b in edges],
                    "withoutEvolution": list(alone),
                }
            )
        )

    def test_form_evolutions(self):
        # Bulbasaur → Ivysaur (as espécies batem); a forma só de batalha,
        # sem evolução.
        self.write_evolutions([("bulbasaur", "ivysaur")], alone=["bulbasaur-battle"])
        data = catalog.build_catalog("v")
        self.assertEqual(
            data["formEvolutions"],
            {
                "evolutions": [[self.bulba_form.pokeapi_id, self.ivy_form.pokeapi_id]],
                "withoutEvolution": [self.battle.pokeapi_id],
            },
        )

    def test_form_evolutions_errors(self):
        for edges, message in (
            # Ao contrário: o Ivysaur não evolui para o Bulbasaur.
            ([("ivysaur", "bulbasaur")], "fora da espécie"),
            ([("bulbasaur", "ivysaur")] * 2, "repetidas"),
            ([("bulbasaur", "missingno")], "formas desconhecidas"),
        ):
            with self.subTest(message=message):
                self.write_evolutions(edges)
                with self.assertRaisesMessage(catalog.CatalogError, message):
                    catalog.build_catalog("v")

    def write_form_changes(self, groups):
        self.form_changes.write_text(
            json.dumps({"sources": [], "notes": [], "groups": groups})
        )

    def make_alt_bulbasaur(self):
        """Outra forma do Bulbasaur, fora de batalha: entra no dex padrão."""
        return f.make_form(
            self.bulba,
            name="bulbasaur-alt",
            pokeapi_id=10002,
            is_default=False,
            version_group=VersionGroup.objects.get(name="scarlet-violet"),
        )

    def test_form_changes(self):
        alt = self.make_alt_bulbasaur()
        self.write_form_changes([["bulbasaur-alt", "bulbasaur"]])
        data = catalog.build_catalog("v")
        self.assertEqual(
            data["formChanges"], [[self.bulba_form.pokeapi_id, alt.pokeapi_id]]
        )

    def test_form_changes_errors(self):
        self.make_alt_bulbasaur()
        for groups, message in (
            ([["bulbasaur", "bulbasaur-alt"], ["bulbasaur"]], "repetidas"),
            ([["bulbasaur"]], "grupo de uma forma"),
            ([["bulbasaur", "missingno"]], "formas desconhecidas"),
            ([["bulbasaur", "ivysaur"]], "entre espécies"),
            # A forma só de batalha não está no dex padrão.
            ([["bulbasaur", "bulbasaur-battle"]], "fora do dex padrão"),
        ):
            with self.subTest(message=message):
                self.write_form_changes(groups)
                with self.assertRaisesMessage(catalog.CatalogError, message):
                    catalog.build_catalog("v")

    def write_evolution_methods(self, *methods):
        self.evolution_methods.write_text(
            json.dumps({"sources": [], "notes": [], "methods": list(methods)})
        )

    BULBA_TEXT = {
        "from": "bulbasaur",
        "to": "ivysaur",
        "text": {"en": "Sunbathe", "pt-BR": "Tomar sol"},
        "link": "https://bulbapedia.bulbagarden.net/wiki/Ivysaur_(Pok%C3%A9mon)",
    }

    @staticmethod
    def make_evolution(group="scarlet-violet", **kwargs):
        """Bulbasaur → Ivysaur no ``group``, por padrão o método padrão."""
        defaults = {
            "from_species": PokemonSpecies.objects.get(name="bulbasaur"),
            "to_species": PokemonSpecies.objects.get(name="ivysaur"),
            "version_group": VersionGroup.objects.get(name=group),
            "trigger": "level-up",
            "is_default": True,
            "conditions": {"min_level": 16},
            "order": 0,
        }
        return EvolutionMethod.objects.create(**(defaults | kwargs))

    def test_evolution_methods(self):
        self.make_evolution()
        self.make_evolution(
            "brilliant-diamond-shining-pearl",
            trigger="use-item",
            is_default=False,
            conditions={
                "item": "leaf-stone",
                "location": "eterna-forest",
                "gender": 1,
                # O 0 vale: Ataque igual à Defesa.
                "relative_physical_stats": 0,
                "allowed_natures": ["hardy", "docile"],
                "condition_expression": {"expression": "EC 100 % 0 ==", "chance": 1.0},
            },
            labels={"leaf-stone": "Leaf Stone", "eterna-forest": "Eterna Forest"},
        )
        # Da forma só de batalha: outro par de formas.
        self.make_evolution(
            from_form="bulbasaur-battle",
            trigger="trade",
            conditions={"held_item": "leaf-stone", "known_move": "vine-whip"},
            labels={"leaf-stone": "Leaf Stone", "vine-whip": "Vine Whip"},
        )
        self.write_evolution_methods(self.BULBA_TEXT)

        data = catalog.build_catalog("v")["evolutionMethods"]

        text = {
            "text": "Tomar sol",
            "texts": {"en": "Sunbathe", "pt-BR": "Tomar sol"},
            "link": self.BULBA_TEXT["link"],
        }
        self.assertEqual(
            data["edges"],
            [
                {
                    "from": self.bulba_form.pokeapi_id,
                    "to": self.ivy_form.pokeapi_id,
                    # Na ordem dos jogos: o BDSP (23) antes do SV (25).
                    "methods": [
                        {
                            "versionGroup": "brilliant-diamond-shining-pearl",
                            "default": False,
                            "trigger": "use-item",
                            "item": "leaf-stone",
                            "location": "eterna-forest",
                            "gender": "female",
                            "relativePhysicalStats": 0,
                            "allowedNatures": ["hardy", "docile"],
                            "chance": 1.0,
                        },
                        {
                            "versionGroup": "scarlet-violet",
                            "default": True,
                            "trigger": "level-up",
                            "minLevel": 16,
                        },
                    ],
                    **text,
                },
                {
                    "from": self.battle.pokeapi_id,
                    "to": self.ivy_form.pokeapi_id,
                    "methods": [
                        {
                            "versionGroup": "scarlet-violet",
                            "default": True,
                            "trigger": "trade",
                            "heldItem": "leaf-stone",
                            "knownMove": "vine-whip",
                        }
                    ],
                    **text,
                },
            ],
        )
        self.assertEqual(
            data["names"],
            {
                "items": {"leaf-stone": "Leaf Stone"},
                "moves": {"vine-whip": "Vine Whip"},
                "locations": {"eterna-forest": "Eterna Forest"},
            },
        )

    def test_without_evolution_methods(self):
        self.assertEqual(
            catalog.build_catalog("v")["evolutionMethods"],
            {"edges": [], "names": {"items": {}, "moves": {}, "locations": {}}},
        )

    def test_evolution_methods_errors(self):
        spin = {"condition_expression": {"expression": "SPIN", "chance": None}}
        bad_link = self.BULBA_TEXT | {"link": "https://exemplo"}
        no_pt = self.BULBA_TEXT | {"text": {"en": "Sunbathe"}}
        to_venusaur = self.BULBA_TEXT | {"to": "venusaur"}
        cases: list[tuple[list[dict[str, Any]], list[dict], str]] = [
            ([{"trigger": "dance"}], [], "gatilhos de evolução desconhecidos"),
            ([{"conditions": {"min_dance": 1}}], [], "condições de evolução"),
            ([{}, {"order": 1}], [], "sem um método padrão"),
            ([{"is_default": False}], [], "sem um método padrão"),
            ([{"conditions": spin}], [], "sem frase curada"),
            ([{"to_form": "missingno"}], [], "formas desconhecidas"),
            ([{}], [self.BULBA_TEXT] * 2, "curadoria de evolução repetida"),
            ([{}], [bad_link], "link fora da Bulbapedia"),
            ([{}], [no_pt], "texto sem os idiomas"),
            ([{}], [to_venusaur], "curadoria de evolução sem métodos"),
        ]
        for methods, curated, message in cases:
            with self.subTest(message=message, methods=methods):
                EvolutionMethod.objects.all().delete()
                for method in methods:
                    self.make_evolution(**method)
                self.write_evolution_methods(*curated)
                with self.assertRaisesMessage(catalog.CatalogError, message):
                    catalog.build_catalog("v")

    def test_curated_text_allows_any_condition(self):
        """O giro do Milcery: sem chance, mas com frase curada."""
        self.make_evolution(
            conditions={"condition_expression": {"expression": "SPIN", "chance": None}}
        )
        self.write_evolution_methods(self.BULBA_TEXT)

        (edge,) = catalog.build_catalog("v")["evolutionMethods"]["edges"]

        self.assertEqual(
            edge["methods"],
            [
                {
                    "versionGroup": "scarlet-violet",
                    "default": True,
                    "trigger": "level-up",
                }
            ],
        )
        self.assertEqual(edge["text"], "Tomar sol")

    @staticmethod
    def write_game_data(file, key, field, value, forms=("ivysaur",)):
        """Arquivo de formas por jogo ou de locks por jogo."""
        file.write_text(
            json.dumps(
                {
                    "sources": [],
                    "notes": [],
                    key: [{field: value, "forms": list(forms)}],
                }
            )
        )

    def write_encounters(self, species, dlc: str | None = "the-teal-mask"):
        encounter = {
            "label": {"en": "Special", "pt-BR": "Especial"},
            "dlc": dlc,
            "species": species,
        }
        self.encounters.write_text(
            json.dumps(
                {
                    "sources": [],
                    "notes": [],
                    "encounters": [
                        encounter
                        | {"name": "special", "versionGroup": "scarlet-violet"},
                        # Jogo que não recebe do HOME: fica de fora.
                        encounter | {"name": "other", "versionGroup": "red-blue"},
                    ],
                }
            )
        )

    def write_exclusives(self, version, dlc, forms):
        self.exclusives.write_text(
            json.dumps(
                {
                    "sources": [],
                    "notes": [],
                    "exclusives": [{"version": version, "dlc": dlc, "forms": forms}],
                }
            )
        )

    def write_locks(self, forms):
        self.locks.write_text(
            json.dumps(
                [
                    {
                        "caption": "Seeds",
                        "description": "",
                        "lockType": "distro-only",
                        "active": True,
                        "forms": forms,
                    }
                ]
            )
        )

    def test_forms_pokemon_species_and_sprites(self):
        data = catalog.build_catalog("catalog-2026.10.03")

        self.assertEqual(data["schemaVersion"], catalog.SCHEMA_VERSION)
        self.assertEqual(data["version"], "catalog-2026.10.03")
        forms = {form["name"]: form for form in data["forms"]}
        self.assertEqual(
            forms["bulbasaur"],
            {
                "id": 1,
                "name": "bulbasaur",
                "formName": "",
                "pokemon": 1,
                "formOrder": 1,
                "isDefault": True,
                "isBattleOnly": False,
                "isMega": False,
                "versionGroup": self.bulba_form.version_group.name,
                "types": ["grass", "poison"],
                "sprite": "pokemon/other/home/1.png",
                "shinySprite": "pokemon/other/home/shiny/1.png",
            },
        )
        self.assertTrue(forms["bulbasaur-battle"]["isBattleOnly"])

        bulba = next(p for p in data["pokemon"] if p["name"] == "bulbasaur")
        self.assertEqual(bulba["species"], "bulbasaur")
        # Status na ordem dos jogos; habilidades pelo slot.
        self.assertEqual([s["stat"] for s in bulba["stats"]], ["hp", "attack", "speed"])
        self.assertEqual(
            bulba["abilities"],
            [{"ability": "chlorophyll", "slot": 3, "isHidden": True}],
        )

        species = {s["name"]: s for s in data["species"]}
        self.assertEqual(species["bulbasaur"]["nationalNumber"], 1)
        self.assertEqual(species["ivysaur"]["evolvesFrom"], "bulbasaur")
        self.assertIsNone(species["bulbasaur"]["evolvesFrom"])

    def test_versions_default_dex_choices_and_locks(self):
        data = catalog.build_catalog("v")

        groups = {g["name"]: g for g in data["versionGroups"]}
        self.assertEqual(groups["scarlet-violet"]["originMark"], "paldea")
        self.assertEqual(groups["scarlet-violet"]["versions"], ["scarlet"])
        versions = {v["name"]: v for v in data["versions"]}
        self.assertTrue(versions["scarlet"]["receivesFromHome"])
        self.assertFalse(versions["yellow"]["receivesFromHome"])
        # O GO (#131): um jogo sem grupo de versão, primeiro da lista.
        self.assertEqual(
            data["versions"][0],
            {
                "name": "pokemon-go",
                "versionGroup": "pokemon-go",
                "receivesFromHome": False,
            },
        )
        self.assertNotIn("pokemon-go", groups)

        self.assertEqual(data["defaultDex"], [1, 2])  # sem a forma de batalha

        choices = data["choices"]
        self.assertIn(
            {
                "value": "poke-ball",
                "label": "Poké Ball",
                "labels": {"en": "Poké Ball", "pt-BR": "Poké Ball"},
                "sprite": "items/poke-ball.png",
            },
            choices["pokeball"],
        )
        water = next(t for t in choices["type"] if t["value"] == "water")
        self.assertEqual(
            water,
            {
                "value": "water",
                "label": "Água",
                "labels": {"en": "Water", "pt-BR": "Água"},
                "sprite": water["sprite"],
            },
        )
        # Rótulo com parâmetro, traduzido em cada idioma.
        nine = next(g for g in choices["generation"] if g["value"] == "generation-ix")
        self.assertEqual(nine["labels"], {"en": "Generation IX", "pt-BR": "Geração IX"})
        self.assertTrue(
            water["sprite"].startswith("types/") and "/small/11.png" in water["sprite"]
        )
        modest = next(n for n in choices["nature"] if n["value"] == "modest")
        self.assertEqual(
            (modest["increased"], modest["decreased"]), ("special-attack", "attack")
        )

        self.assertEqual(
            data["shinyLocks"],
            [
                {
                    "caption": "Seeds",
                    "description": "",
                    "lockType": "distro-only",
                    "active": True,
                    "forms": [1, 2],
                }
            ],
        )

    def test_frlg_is_an_origin_but_not_a_save(self):
        # FRLG do Switch (HOME 4.1.0): só ida, como o Bank. Entra nas pokédex
        # (caçadas, exclusivos, locks) e na marca GBA, mas não recebe do HOME.
        frlg = f.make_version_group(
            name="firered-leafgreen",
            generation="generation-iii",
            versions=["firered"],
            pokedexes=["kanto"],
            order=10,
        )
        f.make_version(name="firered", version_group=frlg)
        self.bulba_species.pokedex_numbers.add(
            PokemonSpeciesDexEntry.objects.create(entry_number=1, pokedex="kanto")
        )
        data = catalog.build_catalog("v")

        versions = {v["name"]: v for v in data["versions"]}
        self.assertFalse(versions["firered"]["receivesFromHome"])
        groups = {g["name"]: g for g in data["versionGroups"]}
        self.assertEqual(groups["firered-leafgreen"]["originMark"], "gba")
        dexes = {d["name"]: d for d in data["pokedexes"]}
        self.assertEqual(
            dexes["kanto"],
            {
                "name": "kanto",
                "label": "Kanto",
                "labels": {"en": "Kanto", "pt-BR": "Kanto"},
                "versionGroups": ["firered-leafgreen"],
                "dlc": None,
                "entries": [["bulbasaur", 1]],
            },
        )

    def test_bank_games_are_origins_but_not_saves(self):
        # Gen VI e VII (backend#107): só ida, pelo Pokémon Bank. Entram nas
        # pokédex (com o nome em pt-BR), nos exclusivos e nos locks, com a
        # marca do jogo, mas não recebem do HOME.
        oras = f.make_version_group(
            name="omega-ruby-alpha-sapphire",
            generation="generation-vi",
            versions=["omega-ruby"],
            pokedexes=["updated-hoenn"],
            order=18,
        )
        f.make_version(name="omega-ruby", version_group=oras)
        sm = f.make_version_group(
            name="sun-moon",
            generation="generation-vii",
            versions=["sun"],
            pokedexes=["original-alola", "original-melemele"],
            order=19,
        )
        f.make_version(name="sun", version_group=sm)
        for dex in ("updated-hoenn", "original-alola", "original-melemele"):
            self.bulba_species.pokedex_numbers.add(
                PokemonSpeciesDexEntry.objects.create(entry_number=1, pokedex=dex)
            )
        self.write_exclusives("sun", None, ["bulbasaur"])
        self.write_game_data(
            self.game_locks, "locks", "version", "omega-ruby", ["bulbasaur"]
        )
        data = catalog.build_catalog("v")

        versions = {v["name"]: v for v in data["versions"]}
        self.assertFalse(versions["omega-ruby"]["receivesFromHome"])
        self.assertFalse(versions["sun"]["receivesFromHome"])
        groups = {g["name"]: g for g in data["versionGroups"]}
        self.assertEqual(groups["omega-ruby-alpha-sapphire"]["originMark"], "kalos")
        self.assertEqual(groups["sun-moon"]["originMark"], "alola")
        dexes = {d["name"]: d for d in data["pokedexes"]}
        self.assertEqual(
            [
                (dexes[name]["label"], dexes[name]["versionGroups"])
                for name in ("updated-hoenn", "original-alola", "original-melemele")
            ],
            [
                ("Hoenn", ["omega-ruby-alpha-sapphire"]),
                ("Alola", ["sun-moon"]),
                ("Melemele", ["sun-moon"]),
            ],
        )
        self.assertEqual(
            data["versionExclusives"],
            [{"version": "sun", "dlc": None, "forms": [self.bulba_form.pokeapi_id]}],
        )
        self.assertEqual(
            data["gameShinyLocks"],
            [{"version": "omega-ruby", "forms": [self.bulba_form.pokeapi_id]}],
        )

    @staticmethod
    def make_victini():
        """Geração 5: fora da nacional do BDSP e de qualquer pokédex."""
        f.make_full_pokemon("victini", 494, national_dex=494)

    def test_pokedexes_of_home_games(self):
        self.make_victini()
        data = catalog.build_catalog("v")

        dexes = {d["name"]: d for d in data["pokedexes"]}
        # Só as dos jogos do HOME, na ordem dos grupos; a nacional do BDSP é
        # derivada (até o nº 493: o Victini fica de fora).
        self.assertEqual(
            list(dexes),
            ["original-sinnoh", "bdsp-national", "paldea", "kitakami", "special"],
        )
        # Pokédex especial: sem número.
        self.assertEqual(
            dexes["special"],
            {
                "name": "special",
                "label": "Especial",
                "labels": {"en": "Special", "pt-BR": "Especial"},
                "versionGroups": ["scarlet-violet"],
                "dlc": "the-teal-mask",
                "entries": [["bulbasaur", None]],
            },
        )
        self.assertEqual(
            dexes["paldea"],
            {
                "name": "paldea",
                "label": "Paldea",
                "labels": {"en": "Paldea", "pt-BR": "Paldea"},
                "versionGroups": ["scarlet-violet"],
                "dlc": None,
                "entries": [["bulbasaur", 9], ["ivysaur", 10]],
            },
        )
        self.assertEqual(dexes["kitakami"]["dlc"], "the-teal-mask")
        self.assertEqual(dexes["kitakami"]["entries"], [["ivysaur", 3]])
        self.assertEqual(dexes["original-sinnoh"]["label"], "Sinnoh")
        self.assertEqual(
            dexes["bdsp-national"],
            {
                "name": "bdsp-national",
                "label": "Nacional",
                "labels": {"en": "National", "pt-BR": "Nacional"},
                "versionGroups": ["brilliant-diamond-shining-pearl"],
                "dlc": None,
                "entries": [["bulbasaur", 1], ["ivysaur", 2]],
            },
        )

        self.assertEqual(
            data["versionExclusives"],
            [{"version": "scarlet", "dlc": "the-teal-mask", "forms": [2]}],
        )
        self.assertEqual(
            data["gameForms"], [{"versionGroup": "scarlet-violet", "forms": [2]}]
        )
        self.assertEqual(data["gameShinyLocks"], [{"version": "scarlet", "forms": [2]}])
        self.assertEqual(
            data["uniqueEncounters"], [{"version": "scarlet", "forms": [2]}]
        )
        self.assertEqual(
            data["alphaForms"], [{"versionGroup": "scarlet-violet", "forms": [2]}]
        )
        self.assertEqual(
            data["shinyMethods"],
            [
                {
                    "id": "sr",
                    "label": "Soft reset",
                    "labels": {"en": "Soft reset", "pt-BR": "Soft reset"},
                    "units": ["resets", "hours"],
                    "versions": ["scarlet"],
                }
            ],
        )
        self.assertEqual(data["schemaVersion"], 1)

    def test_pokedex_without_label_uses_its_name(self):
        f.make_version_group(
            name="legends-za", versions=["legends-za"], pokedexes=["new-dex"]
        )
        data = catalog.build_catalog("v")
        new = next(d for d in data["pokedexes"] if d["name"] == "new-dex")
        self.assertEqual(new["label"], "New Dex")
        self.assertEqual(new["labels"], {"en": "New Dex", "pt-BR": "New Dex"})

    def test_translated_pokedex_label(self):
        f.make_version_group(
            name="sword-shield", versions=["sword"], pokedexes=["isle-of-armor"]
        )
        data = catalog.build_catalog("v")
        dex = next(d for d in data["pokedexes"] if d["name"] == "isle-of-armor")
        self.assertEqual(dex["label"], "Ilha da Armadura")
        self.assertEqual(
            dex["labels"], {"en": "Isle of Armor", "pt-BR": "Ilha da Armadura"}
        )

    def test_bad_special_encounters_fail(self):
        for species, dlc, message in (
            (["missingno"], None, "espécies desconhecidas"),
            (["bulbasaur"], "the-big-dlc", "DLC desconhecida"),
        ):
            with self.subTest(message=message):
                self.write_encounters(species, dlc)
                with self.assertRaisesRegex(catalog.CatalogError, message):
                    catalog.build_catalog("v")
        # Rótulo só em um idioma, mesmo num jogo fora do HOME.
        self.write_encounters(["bulbasaur"])
        data = json.loads(self.encounters.read_text())
        data["encounters"][1]["label"] = "Outro"
        self.encounters.write_text(json.dumps(data))
        with self.assertRaisesRegex(catalog.CatalogError, "sem os idiomas"):
            catalog.build_catalog("v")

    def test_bad_exclusives_fail(self):
        self.make_victini()
        cases = [
            (("scarlet", None, ["missingno"]), "formas desconhecidas"),
            (("yellow", None, ["ivysaur"]), "sem pokédex: yellow"),
            (("scarlet", "the-big-dlc", ["ivysaur"]), "DLC desconhecida"),
            (("brilliant-diamond", None, ["victini"]), "fora das pokédex"),
        ]
        for args, message in cases:
            with self.subTest(message=message):
                self.write_exclusives(*args)
                with self.assertRaisesRegex(catalog.CatalogError, message):
                    catalog.build_catalog("v")

    def test_home_eggs(self):
        """Espécies que só chegam pelo HOME e se caçam por ovo (#128)."""
        self.make_victini()
        self.write_game_data(
            self.home_eggs, "games", "versionGroup", "scarlet-violet", ["victini"]
        )
        data = catalog.build_catalog("v")
        self.assertEqual(
            data["homeEggs"], [{"versionGroup": "scarlet-violet", "forms": [494]}]
        )
        cases = [
            (("scarlet-violet", ["missingno"]), "formas desconhecidas"),
            (("yellow", ["victini"]), "sem pokédex: yellow"),
            # Já está numa pokédex do jogo: não precisa da lista.
            (("scarlet-violet", ["ivysaur"]), "já nas pokédex"),
        ]
        for (group, forms), message in cases:
            with self.subTest(message=message):
                self.write_game_data(
                    self.home_eggs, "games", "versionGroup", group, forms
                )
                with self.assertRaisesRegex(catalog.CatalogError, message):
                    catalog.build_catalog("v")

    def test_bad_game_data_fails(self):
        self.make_victini()
        for file, key, field in (
            (self.game_forms, "games", "versionGroup"),
            (self.alphas, "games", "versionGroup"),
            (self.game_locks, "locks", "version"),
            (self.unique, "encounters", "version"),
        ):
            good = "scarlet-violet" if field == "versionGroup" else "scarlet"
            cases = [
                ((good, ["missingno"]), "formas desconhecidas"),
                (("yellow", ["ivysaur"]), "sem pokédex: yellow"),
                ((good, ["victini"]), "fora das pokédex"),
            ]
            for (value, forms), message in cases:
                with self.subTest(file=file.name, message=message):
                    self.write_game_data(file, key, field, value, forms)
                    with self.assertRaisesRegex(catalog.CatalogError, message):
                        catalog.build_catalog("v")
            self.write_game_data(file, key, field, good)

    def test_origin_balls(self):
        self.write_origin_balls(
            self.origin_game(
                ["the-teal-mask", "scarlet-violet"],
                capture=["luxury-ball", "poke-ball"],
                egg=["moon-ball"],
                gift=["cherish-ball"],
            ),
            self.origin_game(["pokemon-go"], doubt=["great-ball"], capture=[]),
        )

        self.assertEqual(
            catalog.build_catalog("v")["originBalls"],
            [
                {
                    "versionGroup": "pokemon-go",
                    "capture": [],
                    "egg": [],
                    "gift": [],
                    "doubt": ["great-ball"],
                },
                *(
                    {
                        "versionGroup": group,
                        # Na ordem das escolhas, não na do arquivo.
                        "capture": ["poke-ball", "luxury-ball"],
                        "egg": ["moon-ball"],
                        "gift": ["cherish-ball"],
                        "doubt": [],
                    }
                    for group in ("scarlet-violet", "the-teal-mask")
                ),
            ],
        )

    def test_bad_origin_balls_fail(self):
        game = self.origin_game
        cases = [
            ([game(["kalos"])], "grupos desconhecidos: \\['kalos'\\]"),
            ([game(["x-y", "x-y"])], "grupos repetidos"),
            ([game(["scarlet-violet"]), game(["scarlet-violet"])], "grupos repetidos"),
            ([game(["scarlet-violet"], capture=[])], "sem bola"),
            ([game(["scarlet-violet"], capture=["park-ball"])], "desconhecidas"),
            (
                [game(["scarlet-violet"], egg=["poke-ball"])],
                "repetidas em \\['scarlet-violet'\\]: \\['poke-ball'\\]",
            ),
        ]
        f.make_version_group(name="x-y", versions=["x"], pokedexes=[], order=15)
        for games, message in cases:
            with self.subTest(message=message):
                self.write_origin_balls(*games)
                with self.assertRaisesRegex(catalog.CatalogError, message):
                    catalog.build_catalog("v")

    def test_unique_encounters_repeated(self):
        entry = {"version": "scarlet", "forms": ["ivysaur"]}
        cases = [
            ([entry, entry], "versão repetida: scarlet"),
            (
                [{"version": "scarlet", "forms": ["ivysaur", "ivysaur"]}],
                "formas repetidas: \\['ivysaur'\\]",
            ),
        ]
        for encounters, message in cases:
            with self.subTest(message=message):
                self.unique.write_text(
                    json.dumps({"sources": [], "notes": [], "encounters": encounters})
                )
                with self.assertRaisesRegex(catalog.CatalogError, message):
                    catalog.build_catalog("v")

    def test_home_cutoffs(self):
        sm = f.make_version_group(
            name="sun-moon",
            generation="generation-vii",
            versions=["sun"],
            pokedexes=["original-alola"],
            order=19,
        )
        f.make_version(name="sun", version_group=sm)
        until = "2027-02-26T03:00:00Z"
        self.write_cutoffs({"reason": "Bank", "homeUntil": until, "versions": ["sun"]})

        versions = {v["name"]: v for v in catalog.build_catalog("v")["versions"]}
        self.assertEqual(versions["sun"]["homeUntil"], until)
        # Nos outros jogos, a chave não aparece.
        self.assertNotIn("homeUntil", versions["scarlet"])

        cases = [
            ({"homeUntil": "amanhã", "versions": ["sun"]}, "data de corte"),
            ({"homeUntil": "2027-02-26T03:00:00", "versions": ["sun"]}, "UTC"),
            ({"homeUntil": "2027-02-26T03:00:00-03:00", "versions": ["sun"]}, "UTC"),
            ({"homeUntil": until, "versions": ["scarlet"]}, "só de ida: scarlet"),
            ({"homeUntil": until, "versions": ["moon"]}, "só de ida: moon"),
            ({"homeUntil": until, "versions": ["sun", "sun"]}, "repetido: sun"),
        ]
        for cutoff, message in cases:
            with self.subTest(message=message):
                self.write_cutoffs(cutoff)
                with self.assertRaisesRegex(catalog.CatalogError, message):
                    catalog.build_catalog("v")

    def test_bad_shiny_methods_fail(self):
        good = {
            "id": "sr",
            "label": {"en": "SR", "pt-BR": "SR"},
            "units": ["resets"],
            "versions": ["scarlet"],
        }
        cases = [
            ((good | {"label": "SR"},), "sem os idiomas"),
            ((good | {"label": {"en": "SR"}},), "sem os idiomas"),
            ((good | {"label": {"en": "SR", "pt-BR": ""}},), "sem os idiomas"),
            ((good, good), "repetido: sr"),
            ((good | {"units": []},), "unidades inválidas"),
            ((good | {"units": ["laps"]},), "unidades inválidas"),
            ((good | {"versions": ["scarlet", "gold"]},), r"desconhecidas.*gold"),
        ]
        for methods, message in cases:
            with self.subTest(message=message):
                self.write_methods(*methods)
                with self.assertRaisesRegex(catalog.CatalogError, message):
                    catalog.build_catalog("v")

    def test_shiny_odds_with_form_ids(self):
        data = catalog.build_catalog("v")

        rule = {k: v for k, v in self.SR_ODDS.items() if k != "sources"}
        self.assertEqual(
            data["shinyOdds"],
            [
                rule
                | {
                    "charmExceptForms": [2],
                    "note": "Nota.",
                    "notes": {"en": "Note.", "pt-BR": "Nota."},
                }
            ],
        )

    def test_bad_shiny_odds_fail(self):
        good = self.SR_ODDS | {"charmExceptForms": []}
        choice = {
            "id": "a",
            "label": {"en": "A", "pt-BR": "A"},
            "type": "choice",
            "options": [
                {"label": {"en": "x", "pt-BR": "x"}, "rolls": 0},
                {"label": {"en": "y", "pt-BR": "y"}, "rolls": 1},
            ],
        }
        number = {
            "id": "n",
            "label": {"en": "N", "pt-BR": "N"},
            "type": "number",
            "min": 0,
            "max": 9,
        }
        chance = good | {"kind": "chance", "rolls": None}
        cases = [
            ((good | {"note": "Nota."},), "sem os idiomas"),
            ((good | {"modifiers": [choice | {"label": "A"}]},), "sem os idiomas"),
            (
                (good | {"modifiers": [choice | {"options": [{"label": "x"}]}]},),
                "sem os idiomas",
            ),
            ((good | {"method": "dexnav"},), "método desconhecido: dexnav"),
            ((good | {"versions": ["yellow"]},), r"fora dos jogos.*yellow"),
            ((good, good), "repetidas: sr em scarlet"),
            ((good | {"kind": "magic"},), "tipo ou base inválidos"),
            ((good | {"base": 100},), "tipo ou base inválidos"),
            ((good | {"rolls": 0},), "sem sorteios"),
            ((chance,), "sem chance"),
            ((good | {"chain": {"steps": []}},), "fora de ordem"),
            (
                (good | {"chain": {"steps": [{"from": 1, "rolls": 0}]}},),
                "fora de ordem",
            ),
            ((chance | {"chain": {"steps": [{"from": 0, "rolls": 1}]}},), "sem odds"),
            ((good | {"modifiers": [choice, choice]},), "repetido em sr"),
            ((good | {"modifiers": [choice | {"options": []}]},), "sem opções"),
            ((good | {"modifiers": [number | {"min": 9}]},), "faixa inválida"),
            ((good | {"modifiers": [choice | {"type": "slider"}]},), "tipo de mod"),
            (
                (
                    good
                    | {
                        "modifiers": [number | {"when": {"modifier": "a", "option": 0}}]
                    },
                ),
                "condição inválida",
            ),
            (
                (
                    good
                    | {
                        "modifiers": [
                            choice,
                            number | {"when": {"modifier": "a", "option": 2}},
                        ]
                    },
                ),
                "condição inválida",
            ),
            (
                (
                    chance
                    | {
                        "modifiers": [choice],
                        "table": {"rows": "a", "columns": "n", "odds": [[1]]},
                    },
                ),
                "tabela",
            ),
            (
                (
                    chance
                    | {
                        "modifiers": [choice, choice | {"id": "b"}],
                        "table": {"rows": "a", "columns": "b", "odds": [[1, 2]]},
                    },
                ),
                "tabela",
            ),
            (
                (
                    chance
                    | {
                        "modifiers": [choice, choice | {"id": "b"}],
                        "table": {"rows": "a", "columns": "b", "odds": [[1, 2], [3]]},
                    },
                ),
                "tabela",
            ),
            ((good | {"charmExceptForms": ["missingno"]},), "missingno"),
        ]
        for rules, message in cases:
            with self.subTest(message=message):
                self.write_odds(*rules)
                with self.assertRaisesRegex(catalog.CatalogError, message):
                    catalog.build_catalog("v")
        valid = chance | {
            "odds": 300,
            "modifiers": [choice, choice | {"id": "b"}],
            "table": {"rows": "a", "columns": "b", "odds": [[1, None], [3, 4]]},
            "chain": {"steps": [{"from": 0, "odds": 9}]},
        }
        self.write_odds(valid)
        self.assertEqual(catalog.build_catalog("v")["shinyOdds"][0]["odds"], 300)

    def test_unknown_lock_form_fails(self):
        self.write_locks(["bulbasaur", "missingno"])

        with self.assertRaisesRegex(catalog.CatalogError, "missingno"):
            catalog.build_catalog("v")
        with self.assertRaisesRegex(CommandError, "missingno"):
            call_command("exportcatalog", "--output", str(self.tmp), stdout=StringIO())

    def test_command_writes_compact_json(self):
        out = StringIO()
        call_command(
            "exportcatalog",
            "--output",
            str(self.tmp / "out"),
            "--catalog-version",
            "catalog-2026.01.02",
            stdout=out,
        )

        file = self.tmp / "out" / "catalog.json"
        data = json.loads(file.read_text(encoding="utf-8"))
        self.assertEqual(data["version"], "catalog-2026.01.02")
        self.assertNotIn("\n", file.read_text(encoding="utf-8"))
        self.assertIn("catalog-2026.01.02", out.getvalue())
        self.assertIn("forms=3", out.getvalue())
        # Os golpes, à parte, com a versão no nome; o catálogo só aponta.
        self.assertEqual(data["movesFile"], "moves-2026.01.02.json")
        moves = json.loads(
            (self.tmp / "out" / "moves-2026.01.02.json").read_text(encoding="utf-8")
        )
        self.assertEqual(moves["version"], "catalog-2026.01.02")
        self.assertIn("moves-2026.01.02.json (", out.getvalue())

    @staticmethod
    def make_move(name, **kwargs):
        defaults = {
            "label": name.title(),
            "pp": 35,
            "priority": 0,
            "damage_class": "physical",
            "generation": "generation-i",
            "target": "selected-pokemon",
            "type": "normal",
        }
        return Move.objects.create(name=name, **(defaults | kwargs))

    def learn(self, move, method="level-up", level=1, group="scarlet-violet", **kw):
        return PokemonMoveLearn.objects.create(
            pokemon=kw.get("pokemon", self.bulba),
            move=move,
            version_group=VersionGroup.objects.get(name=group),
            method=method,
            level=level,
        )

    def test_moves_file(self):
        tackle = self.make_move("tackle", power=40, accuracy=100, effect="Hits.")
        vine = self.make_move(
            "vine-whip",
            label="Vine Whip",
            type="grass",
            power=45,
            accuracy=100,
            pp=25,
            past_values=[
                {
                    "version_group": "brilliant-diamond-shining-pearl",
                    "power": 35,
                    "accuracy": None,
                    "pp": 15,
                    "type": None,
                }
            ],
        )
        # Ninguém aprende: fica de fora.
        self.make_move("splash")
        self.learn(vine, level=3)
        self.learn(tackle)
        self.learn(vine, "machine", 0)
        self.learn(tackle, group="brilliant-diamond-shining-pearl")
        self.learn(tackle, "egg", 0, pokemon=self.ivy_form.pokemon)
        sv = VersionGroup.objects.get(name="scarlet-violet")
        MoveMachine.objects.create(move=vine, version_group=sv, item="tm2")
        # De um jogo sem ninguém aprendendo nada: fica de fora.
        MoveMachine.objects.create(
            move=vine,
            version_group=VersionGroup.objects.get(name="the-teal-mask"),
            item="tm9",
        )

        data = catalog.build_moves("catalog-2026.01.02")

        self.assertEqual(data["version"], "catalog-2026.01.02")
        self.assertEqual([m["name"] for m in data["moves"]], ["tackle", "vine-whip"])
        self.assertEqual(
            data["moves"][0],
            {
                "name": "tackle",
                "label": "Tackle",
                "type": "normal",
                "category": "physical",
                "power": 40,
                "accuracy": 100,
                "pp": 35,
                "priority": 0,
                "target": "selected-pokemon",
                "effect": "Hits.",
            },
        )
        self.assertEqual(
            data["moves"][1]["past"],
            [
                {
                    "versionGroup": "brilliant-diamond-shining-pearl",
                    "power": 35,
                    "accuracy": None,
                    "pp": 15,
                    "type": None,
                }
            ],
        )
        # Na ordem dos jogos.
        self.assertEqual(
            data["versionGroups"], ["brilliant-diamond-shining-pearl", "scarlet-violet"]
        )
        self.assertEqual(data["methods"], list(catalog.MOVE_LEARN_METHODS))
        level, machine, egg = 0, 1, 2
        self.assertEqual(
            data["learnsets"],
            {
                str(self.bulba.pokeapi_id): {
                    "0": [0, level, 1],
                    # Por modo e nível: Tackle (Nv. 1), Vine Whip (Nv. 3), a TM.
                    "1": [0, level, 1, 1, level, 3, 1, machine, 0],
                },
                str(self.ivy_form.pokemon.pokeapi_id): {"1": [0, egg, 0]},
            },
        )
        self.assertEqual(data["machines"], {"scarlet-violet": {"1": "tm2"}})

    def test_held_items(self):
        sv = VersionGroup.objects.get(name="scarlet-violet")
        bdsp = VersionGroup.objects.get(name="brilliant-diamond-shining-pearl")
        leftovers = HeldItem.objects.create(name="leftovers", label="Leftovers")
        leftovers.version_groups.set([sv, bdsp])
        HeldItem.objects.create(
            name="ability-shield", label="Ability Shield"
        ).version_groups.set([sv])
        HeldItem.objects.create(
            name="berserk-gene", label="Berserk Gene", has_sprite=False
        )

        self.assertEqual(
            catalog.build_catalog("v")["heldItems"],
            {
                # Em ordem de nome; sem sprite quando a PokéAPI não tem o item.
                "items": [
                    {
                        "name": "ability-shield",
                        "label": "Ability Shield",
                        "sprite": "items/ability-shield.png",
                    },
                    {"name": "berserk-gene", "label": "Berserk Gene", "sprite": None},
                    {
                        "name": "leftovers",
                        "label": "Leftovers",
                        "sprite": "items/leftovers.png",
                    },
                ],
                # Os grupos na ordem dos jogos; os sem item ficam de fora.
                "versionGroups": {
                    "brilliant-diamond-shining-pearl": [2],
                    "scarlet-violet": [0, 2],
                },
            },
        )

    def test_moves_file_without_moves(self):
        self.assertEqual(
            catalog.build_moves("v"),
            {
                "schemaVersion": catalog.SCHEMA_VERSION,
                "version": "v",
                "moves": [],
                "versionGroups": [],
                "methods": list(catalog.MOVE_LEARN_METHODS),
                "learnsets": {},
                "machines": {},
            },
        )

    def test_unknown_learn_method_fails(self):
        self.learn(self.make_move("tackle"), "dance")

        with self.assertRaisesMessage(catalog.CatalogError, "dance"):
            catalog.build_moves("v")

    def test_catalog_does_not_carry_the_moves(self):
        """O catálogo, que o app baixa ao abrir, não leva os golpes."""
        self.learn(self.make_move("tackle"))

        data = catalog.build_catalog("catalog-2026.01.02")

        self.assertEqual(data["movesFile"], "moves-2026.01.02.json")
        self.assertNotIn("tackle", json.dumps(data))


class ShippedVersionExclusivesTests(TestCase):
    def test_file_is_well_formed(self):
        data = json.loads(catalog.VERSION_EXCLUSIVES_FILE.read_text(encoding="utf-8"))
        self.assertEqual(set(data), {"sources", "notes", "exclusives"})
        self.assertTrue(data["sources"])
        game = {
            "lets-go-pikachu": "lgpe",
            "lets-go-eevee": "lgpe",
            "sword": "swsh",
            "shield": "swsh",
            "brilliant-diamond": "bdsp",
            "shining-pearl": "bdsp",
            "scarlet": "sv",
            "violet": "sv",
            "firered": "frlg",
            "leafgreen": "frlg",
            "x": "xy",
            "y": "xy",
            "omega-ruby": "oras",
            "alpha-sapphire": "oras",
            "sun": "sm",
            "moon": "sm",
            "ultra-sun": "usum",
            "ultra-moon": "usum",
        }
        seen = set()
        for group in data["exclusives"]:
            with self.subTest(version=group["version"], dlc=group["dlc"]):
                self.assertEqual(set(group), {"version", "dlc", "forms"})
                self.assertIn(group["dlc"], (None, *catalog.DLC_VERSION_GROUPS))
                self.assertTrue(group["forms"])
                # Uma forma não é exclusiva das duas versões do mesmo jogo.
                for form in group["forms"]:
                    key = (game[group["version"]], form)
                    self.assertNotIn(key, seen)
                    seen.add(key)


class ShippedGameDataTests(TestCase):
    def test_files_are_well_formed(self):
        for file, key, field in (
            (catalog.REGIONAL_FORMS_FILE, "games", "versionGroup"),
            (catalog.ALPHA_FORMS_FILE, "games", "versionGroup"),
            (catalog.HOME_EGGS_FILE, "games", "versionGroup"),
            (catalog.GAME_SHINY_LOCKS_FILE, "locks", "version"),
            (catalog.UNIQUE_ENCOUNTERS_FILE, "encounters", "version"),
        ):
            data = json.loads(file.read_text(encoding="utf-8"))
            with self.subTest(file=file.name):
                self.assertEqual(set(data), {"sources", "notes", key})
                self.assertTrue(data["sources"])
                values = [entry[field] for entry in data[key]]
                self.assertEqual(len(values), len(set(values)))
                for entry in data[key]:
                    self.assertEqual(set(entry), {field, "forms"})
                    self.assertEqual(entry["forms"], sorted(set(entry["forms"])))


class ShippedOriginBallsTests(TestCase):
    def test_file_is_well_formed(self):
        data = json.loads(catalog.ORIGIN_BALLS_FILE.read_text(encoding="utf-8"))
        self.assertEqual(set(data), {"sources", "notes", "games"})
        self.assertTrue(data["sources"])
        groups = [g for game in data["games"] for g in game["versionGroups"]]
        self.assertEqual(len(groups), len(set(groups)))
        for game in data["games"]:
            with self.subTest(groups=game["versionGroups"]):
                self.assertLessEqual(
                    set(game) - {"note"},
                    {"versionGroups", *catalog.ORIGIN_BALL_PATHS},
                )
                balls = [b for p in catalog.ORIGIN_BALL_PATHS for b in game[p]]
                self.assertTrue(balls)
                self.assertEqual(len(balls), len(set(balls)))
                self.assertLessEqual(set(balls), set(Pokeball.values))

    def test_legends_arceus_hisui_balls_and_cherish(self):
        # Confirmado pelo usuário: sem Master Ball no Legends: Arceus; as
        # capturas são nas bolas de Hisui, e as distribuições na Cherish
        # Ball (#154).
        data = json.loads(catalog.ORIGIN_BALLS_FILE.read_text(encoding="utf-8"))
        (game,) = [g for g in data["games"] if "legends-arceus" in g["versionGroups"]]
        self.assertTrue(all(b.startswith("la") for b in game["capture"]))
        self.assertEqual(game["gift"], ["cherish-ball"])
        self.assertEqual(game["egg"] + game["doubt"], [])


class ShippedShinyMethodsTests(TestCase):
    def test_file_is_well_formed(self):
        data = json.loads(catalog.SHINY_METHODS_FILE.read_text(encoding="utf-8"))
        self.assertEqual(set(data), {"sources", "notes", "methods"})
        self.assertTrue(data["sources"])
        ids = [m["id"] for m in data["methods"]]
        self.assertEqual(len(ids), len(set(ids)))
        for method in data["methods"]:
            with self.subTest(id=method["id"]):
                self.assertEqual(set(method), {"id", "label", "units", "versions"})
                catalog._text(method["id"], method["label"])  # en e pt-BR
                self.assertTrue(method["units"])
                self.assertLessEqual(set(method["units"]), catalog.SHINY_METHOD_UNITS)
                self.assertTrue(method["versions"])
                self.assertEqual(len(method["versions"]), len(set(method["versions"])))


class ShippedShinyOddsTests(TestCase):
    def setUp(self):
        self.data = json.loads(catalog.SHINY_ODDS_FILE.read_text(encoding="utf-8"))
        self.methods = json.loads(
            catalog.SHINY_METHODS_FILE.read_text(encoding="utf-8")
        )["methods"]

    def test_file_is_well_formed(self):
        self.assertEqual(set(self.data), {"sources", "notes", "rules"})
        self.assertTrue(self.data["sources"])
        for rule in self.data["rules"]:
            with self.subTest(method=rule["method"], versions=rule["versions"]):
                self.assertIn(rule["kind"], catalog.SHINY_ODDS_KINDS)
                self.assertIn(rule["base"], catalog.SHINY_ODDS_BASES)
                self.assertTrue(rule["sources"])
                self.assertEqual(
                    rule["charmExceptForms"], sorted(set(rule["charmExceptForms"]))
                )
                # Todo texto em en e pt-BR: nota, modificadores e opções.
                if "note" in rule:
                    catalog._text(rule["method"], rule["note"])
                for modifier in rule["modifiers"]:
                    catalog._text(modifier["id"], modifier["label"])
                    for option in modifier.get("options", []):
                        catalog._text(modifier["id"], option["label"])

    def test_gifts_never_get_the_charm(self):
        # Bug da v2.10.1: a Type: Null (presente) com o Charm no Ultra Moon.
        # Presentes e trocas no jogo não ganham o Charm (Bulbapedia).
        cases = [
            ("ultra-moon", "type-null"),
            ("sun", "type-null"),
            ("x", "froakie"),
            ("omega-ruby", "beldum"),
            ("lets-go-eevee", "lapras"),
        ]
        for version, form in cases:
            with self.subTest(version=version, form=form):
                rule = next(
                    r
                    for r in self.data["rules"]
                    if r["method"] == "soft-reset" and version in r["versions"]
                )
                self.assertIn(form, rule["charmExceptForms"])

    def test_every_method_of_every_save_game_has_one_rule(self):
        # Nada pela metade: todo par método × jogo ligado ao HOME tem regra,
        # e uma só.
        expected = sorted(
            (m["id"], v)
            for m in self.methods
            for v in m["versions"]
            if v in HOME_ORIGIN_VERSIONS
        )
        pairs = sorted(
            (rule["method"], v) for rule in self.data["rules"] for v in rule["versions"]
        )
        self.assertEqual(pairs, expected)

    def test_some_known_odds(self):
        rules = {
            (rule["method"], v): rule
            for rule in self.data["rules"]
            for v in rule["versions"]
        }
        # Exemplos da curadoria (docs/roadmap/ideias/odds-das-cacadas.md).
        self.assertEqual(rules[("random", "brilliant-diamond")]["charm"], None)
        self.assertEqual(rules[("eggs", "sword")]["charm"], 1)
        self.assertEqual(rules[("masuda", "scarlet")]["rolls"], 6)
        self.assertEqual(rules[("random", "legends-arceus")]["charm"], 3)
        self.assertEqual(rules[("random", "firered")]["base"], 8192)
        self.assertIn("regidrago", rules[("soft-reset", "sword")]["charmExceptForms"])
        self.assertEqual(rules[("sos", "sun")]["chain"]["resetAfter"], 255)
        self.assertNotIn("resetAfter", rules[("sos", "ultra-sun")]["chain"])
        radar = rules[("poke-radar", "x")]["chain"]["steps"]
        self.assertEqual([radar[1]["odds"], radar[40]["odds"]], [7900, 100])
        self.assertEqual(
            rules[("chain-fishing", "omega-ruby")]["chain"]["steps"][-1],
            {"from": 20, "rolls": 40},
        )


class ShippedHomeCutoffsTests(TestCase):
    def test_bank_games_end_with_the_bank(self):
        data = json.loads(catalog.HOME_CUTOFFS_FILE.read_text(encoding="utf-8"))
        self.assertEqual(set(data), {"sources", "notes", "cutoffs"})
        self.assertTrue(data["sources"])
        (bank,) = data["cutoffs"]
        self.assertEqual(bank["homeUntil"], "2027-02-26T03:00:00Z")
        self.assertEqual(
            set(bank["versions"]),
            set(HOME_ORIGIN_VERSIONS)
            - set(HOME_TRANSFER_VERSIONS)
            - {"firered", "leafgreen"},
        )


class ShippedSpecialEncountersTests(TestCase):
    def test_file_is_well_formed(self):
        data = json.loads(catalog.SPECIAL_ENCOUNTERS_FILE.read_text(encoding="utf-8"))
        self.assertEqual(set(data), {"sources", "notes", "encounters"})
        for encounter in data["encounters"]:
            with self.subTest(name=encounter["name"]):
                self.assertEqual(
                    set(encounter),
                    {"name", "label", "versionGroup", "dlc", "species"},
                )
                self.assertIn(encounter["dlc"], (None, *catalog.DLC_VERSION_GROUPS))
                catalog._text(encounter["name"], encounter["label"])
                self.assertEqual(
                    len(encounter["species"]), len(set(encounter["species"]))
                )


class ShippedShinyLocksTests(TestCase):
    def test_file_is_well_formed(self):
        locks = json.loads(catalog.SHINY_LOCKS_FILE.read_text(encoding="utf-8"))
        captions = [lock["caption"] for lock in locks]
        self.assertEqual(len(captions), len(set(captions)))
        for lock in locks:
            with self.subTest(caption=lock["caption"]):
                self.assertEqual(
                    set(lock), {"caption", "description", "lockType", "active", "forms"}
                )
                self.assertIn(lock["lockType"], {"distro-only", "unobtainable"})
                self.assertTrue(lock["forms"])


class ShippedFormChangesTests(TestCase):
    def test_file_is_well_formed(self):
        data = json.loads(catalog.FORM_CHANGES_FILE.read_text(encoding="utf-8"))
        self.assertEqual(set(data), {"sources", "notes", "groups"})
        self.assertTrue(data["sources"])
        names = [name for group in data["groups"] for name in group]
        self.assertEqual(len(names), len(set(names)))
        for group in data["groups"]:
            self.assertGreaterEqual(len(group), 2)
        # Os casos pedidos na issue (#145) e os que não podem entrar.
        for form in ("landorus-therian", "tornadus-therian", "hoopa-unbound"):
            self.assertIn(form, names)
        for form in ("giratina-origin", "vivillon-poke-ball", "kyurem-white"):
            self.assertNotIn(form, names)


class ShippedRegionalEvolutionsTests(TestCase):
    def test_file_is_well_formed(self):
        data = json.loads(catalog.REGIONAL_EVOLUTIONS_FILE.read_text(encoding="utf-8"))
        self.assertEqual(
            set(data), {"sources", "notes", "evolutions", "withoutEvolution"}
        )
        self.assertTrue(data["sources"])
        edges = [(e["from"], e["to"]) for e in data["evolutions"]]
        for entry in data["evolutions"]:
            self.assertEqual(set(entry), {"from", "to"})
        self.assertEqual(len(edges), len(set(edges)))
        alone = data["withoutEvolution"]
        self.assertEqual(alone, sorted(set(alone)))
        # Uma forma sem evolução não aparece numa aresta.
        self.assertFalse(set(alone) & {n for edge in edges for n in edge})
        # As formas regionais das famílias que evoluem estão todas aqui.
        names = {n for edge in edges for n in edge}
        for form in (
            "rattata-alola",
            "meowth-galar",
            "growlithe-hisui",
            "wooper-paldea",
        ):
            self.assertIn(form, names)
