<div align="center">

# bsc-sched-check

**Français** · [English](README.md)

**Le Verilog produit par `bsc` fait-il vraiment ce que dit l'ordonnancement de `bsc` ?**<br/>
La réponse en une vérification de modèle, pour tous les états et toutes les entrées.

[![CI](https://github.com/aizelin/bsc-sched-check/actions/workflows/ci.yml/badge.svg)](https://github.com/aizelin/bsc-sched-check/actions/workflows/ci.yml)
[![Version](https://img.shields.io/github/v/release/aizelin/bsc-sched-check?color=283272)](https://github.com/aizelin/bsc-sched-check/releases)
[![Licence : Apache-2.0](https://img.shields.io/badge/licence-Apache--2.0-blue)](LICENSE)
[![Python 3.9+](https://img.shields.io/badge/python-3.9%2B-283272)](pyproject.toml)
![Dépendances Python : aucune](https://img.shields.io/badge/d%C3%A9pendances%20Python-aucune-2e7d32)
![Statut : alpha](https://img.shields.io/badge/statut-alpha-c2410c)

[Pourquoi cet outil](#pourquoi-cet-outil) · [Principe](#principe) · [Installation](#installation) · [Démarrage rapide](#démarrage-rapide) · [Usage](#usage) · [Ce qui est prouvé](#ce-qui-est-prouvé) · [Ce qui n'est pas prouvé](#ce-qui-nest-pas-prouvé) · [Entrées prises en charge](#entrées-prises-en-charge) · [Questions fréquentes](#questions-fréquentes) · [Tests](#tests) · [Contribuer](#contribuer)

</div>

---

`bsc-sched-check` est un **validateur de traduction** pour le compilateur
[Bluespec](https://github.com/B-Lang-org/bsc). À partir du Verilog que `bsc` a produit pour un module et de
l'ordonnancement qu'il a affiché, il pose une question à un solveur : *en un cycle d'horloge, depuis n'importe quel état et
pour n'importe quelle entrée, le matériel fait-il exactement ce que ferait l'exécution des règles déclenchées, l'une
après l'autre, dans l'ordre affiché ?* Si oui, vous obtenez `PASS`. Sinon, `FAIL` et un chronogramme du cycle où les deux
divergent.

C'est un seul fichier Python, bibliothèque standard seulement, qui s'appuie sur
[SymbiYosys](https://github.com/YosysHQ/sby) et [Yices](https://yices.csl.sri.com/).

## Pourquoi cet outil

Un circuit Bluespec est un ensemble de **règles** : des actions gardées, chacune d'apparence atomique. Le compilateur en
déclenche plusieurs dans le même cycle et promet le même résultat que si elles s'exécutaient **une par une**, dans un
*ordre logique d'exécution* qu'il calcule (`bsc -show-schedule` l'affiche). Chaque règle voit l'état laissé par les
précédentes et ne se déclenche que si sa garde est vraie dans cet état.

Ce qui part en fabrication est le Verilog produit, pas les règles. Entre les deux se trouvent l'ordonnanceur (urgence,
conflits, ordre) et le générateur de code. Si l'un des deux se trompe sur un cas, deux règles écrivent le même registre
dans le même cycle, ou une règle se déclenche alors qu'une règle en conflit devait la bloquer, et **le circuit cesse sans
bruit de se comporter comme une suite de règles**. La simulation ne le voit que si un test tombe sur ce cycle.

C'est surtout important quand on raisonne sur la sémantique des règles, par exemple en prouvant des propriétés d'un modèle
Bluespec : le lien entre les règles et le Verilog est alors une hypothèse non vérifiée. `bsc-sched-check` la contrôle **à
chaque compilation, sans avoir à faire confiance à l'ordonnanceur**.

| Vous avez | Vous voulez | L'outil donne |
|---|---|---|
| un circuit Bluespec qui passe en simulation | savoir si le Verilog suit l'ordonnancement affiché par `bsc` | un verdict sur **tous** les états, pas seulement ceux que vos tests atteignent |
| des preuves ou des relectures faites sur le modèle à règles | combler l'écart avec le Verilog | un contrôle, à chaque compilation, du passage des règles au Verilog |
| une directive d'ordonnancement ou une nouvelle version du compilateur | voir si quelque chose a bougé | un test de non-régression pour votre CI |

## Principe

```mermaid
flowchart LR
  BSV["Design.bsv"] -->|"bsc -verilog -keep-fires<br/>-show-schedule"| V["mkTop.v"]
  BSV --> S["mkTop.sched<br/>ordre logique d'exécution"]
  V --> T(["bsc-sched-check"])
  S --> T
  T --> M["miter.v + check.sby"]
  M -->|"SymbiYosys + Yices"| R{{"PASS<br/>ou FAIL + VCD"}}
```

L'outil réécrit le Verilog en fonction d'état suivant du module (les registres d'état deviennent des entrées, les
décisions `WILL_FIRE_RL_*` sont coupées, les instances de FIFO2 sont remplacées par leur fonction d'état suivant). Il
construit ensuite un **miter** : d'un côté le matériel, rebouclé sur ses propres décisions de déclenchement ; de l'autre
une chaîne de copies du module, une par élément de l'ordre logique. Chaque copie n'exécute que son élément, seulement si le
matériel l'a déclenché, sur l'état laissé par la copie précédente.

```mermaid
flowchart LR
  S0(("état S")) --> H["matériel H<br/>un cycle d'horloge"] --> N1(("état suivant N"))
  S0 --> C1["copie : r1<br/>si H l'a déclenchée"] --> C2["copie : r2<br/>si H l'a déclenchée"] --> C3["copie : set<br/>si H l'a déclenchée"] --> N2(("état N'"))
  N1 -. "doivent être égaux" .- N2
```

- **Validation de traduction d'une exécution de `bsc`.** L'ordonnanceur n'est pas de confiance ; sa sortie est contrôlée.
- **Tous les états, toutes les entrées.** La propriété vaut pour tout état des registres et des FIFO, pas seulement les
  états atteignables.
- **Autotest compris.** `--mutate-fire R` fabrique un ordonnanceur qui déclenche trop souvent la règle `R` ; le contrôle
  doit le refuser.
- **Sans dépendance Python.** Un seul fichier, bibliothèque standard seulement.

## Prérequis

- Python 3.9 ou plus récent.
- Le [compilateur Bluespec](https://github.com/B-Lang-org/bsc) libre pour produire les entrées (testé avec la version
  2026.07.1).
- Yosys, SymbiYosys et Yices pour `--run`, par exemple ceux de
  l'[OSS CAD Suite](https://github.com/YosysHQ/oss-cad-suite-build).

## Installation

```sh
pipx install git+https://github.com/aizelin/bsc-sched-check@v0.1.0
# ou, dans un environnement virtuel :
python -m pip install git+https://github.com/aizelin/bsc-sched-check@v0.1.0
```

Cela installe la commande `bsc-sched-check`. L'outil s'utilise aussi sans installation :
`python3 bsc_sched_check.py ...`.

## Démarrage rapide

> [!IMPORTANT]
> Compilez avec `-keep-fires` (l'outil a besoin des signaux `CAN_FIRE_RL_*` et `WILL_FIRE_RL_*`) et `-show-schedule`.

```console
$ bsc -verilog -keep-fires -show-schedule -g mkConflict Conflict.bsv   # écrit mkConflict.v et mkConflict.sched
$ bsc-sched-check --run --tools ~/oss-cad-suite mkConflict.v mkConflict.sched out
mkConflict: 2 registers, 0 FIFO2, 2 rules, chain of 3 copies (r1, r2, set), 6 assertions
PASS: 6 assertions hold
```

Voici le même module avec un ordonnanceur qui déclenche la règle `r1` quoi que dise sa garde. Le contrôle doit le
refuser :

```console
$ bsc-sched-check --run --tools ~/oss-cad-suite --mutate-fire r1 mkConflict.v mkConflict.sched out-mut
mkConflict: 2 registers, 0 FIFO2, 2 rules, chain of 3 copies (r1, r2, set), 6 assertions; MUTANT: rule r1 fed WILL_FIRE=1
FAIL: scheduler mismatch; 1 failing assertion(s)
```

Un échec laisse un contre-exemple VCD dans `out-mut/check/engine_0/` : ouvrez-le dans GTKWave pour voir le cycle.

<details>
<summary><b>Le module de cet exemple</b> (<code>tests/bsv/Conflict.bsv</code>) et l'ordonnancement affiché par <code>bsc</code></summary>

```bsv
(* synthesize *)
module mkConflict(ConflictIfc);
  Reg#(Bit#(8)) a <- mkReg(0);
  Reg#(Bit#(8)) b <- mkReg(1);

  // r1 reads b and writes a; r2 reads a and writes b: neither can precede the other.
  (* descending_urgency = "r2, r1" *)
  rule r1 (a < 200);
    a <= b + 1;
  endrule

  rule r2 (b != 7);
    b <= a;
  endrule

  method Action set(Bit#(8) v);
    a <= v;
  endmethod

  method Bit#(8) get() = a;
endmodule
```

```text
Rule: r1
Predicate: a < 8'd200
Blocking rules: r2

Rule: r2
Predicate: ! (b == 8'd7)
Blocking rules: (none)

Logical execution order: get, r1, r2, set
```

`r1` et `r2` sont en conflit : `bsc` fait donc bloquer `r1` par `r2` et fixe l'ordre `get, r1, r2, set`. Le contrôle
confirme que le Verilog produit les déclenche ainsi et calcule l'état que cet ordre implique.

</details>

## Usage

```text
bsc-sched-check [options] <top.v> <schedule> <outdir>
```

| Argument ou option | Sens |
|---|---|
| `<top.v>` | Verilog de `bsc -verilog -keep-fires` pour un module |
| `<schedule>` | le fichier `.sched` de `bsc -show-schedule`, ou un fichier texte avec un nom d'élément par ligne |
| `<outdir>` | reçoit `<top>_ns.v`, `fifo2_ns.v`, `miter.v` et `check.sby` |
| `--run` | lance aussi SymbiYosys sur les fichiers produits (sans elle, les fichiers sont seulement écrits) |
| `--tools DIR` | dossier contenant `bin/yosys`, `bin/sby` et `bin/yices`, s'ils ne sont pas dans le `PATH` |
| `--list-parts` | affiche les identifiants des assertions et s'arrête |
| `--only ID` | garde une seule assertion : un cône d'influence plus petit aide le solveur sur les grands circuits |
| `--mutate-fire R` | autotest : impose au matériel `WILL_FIRE_RL_R = 1` quelle que soit sa garde ; le contrôle doit échouer |
| `--version` | affiche la version et sort |

| Code de retour | Sens |
|:-:|---|
| **0** | toutes les assertions sont vraies |
| **1** | une assertion échoue : le matériel et l'ordre logique divergent (un contre-exemple VCD est laissé dans `<outdir>`) |
| **2** | entrée non prise en charge ou erreur d'outil |

## Ce qui est prouvé

Pour un module, pour **tout** état des registres et des FIFO2 et toute entrée, en un cycle d'horloge :

| Assertion | Nom | Ce qu'elle dit |
|:-:|---|---|
| **A** | gardes | toute règle déclenchée par le matériel a son prédicat (`CAN_FIRE_RL_r`) vrai dans l'état que lui présente l'ordre logique ; toute méthode appelée a son `RDY_` vrai dans cet état |
| **B** | atomicité et conflits | exécuter un par un les éléments déclenchés, dans l'ordre logique, depuis l'état du début de cycle, donne exactement l'état suivant du matériel, pour chaque registre et chaque FIFO2 (première case comparée si non vide, seconde si pleine). Un conflit mal traité, un ordre faux ou une règle déclenchée alors qu'elle devait être bloquée se voient ici |
| **Q** | contrôle préalable | sans règle déclenchée ni méthode appelée, aucun état ne change. Cela protège l'hypothèse propre à l'outil (voir plus bas) ; un échec est signalé comme entrée non prise en charge |

Hypothèse sur l'environnement : une méthode n'est appelée que si son `RDY_` est vrai, et les états d'une FIFO2 sont les
trois états atteignables.

## Ce qui n'est pas prouvé

> [!WARNING]
> `bsc-sched-check` est un logiciel en version alpha. Lisez cette liste avant de vous fier à un `PASS`.

- Pas une preuve que l'ordonnancement de `bsc` est *bon* (choix d'urgence, performances), seulement que le Verilog le
  respecte.
- Un cycle depuis un état quelconque : ni propriété sur plusieurs cycles, ni vivacité, ni atteignabilité. Un état
  inatteignable peut en principe donner un faux échec (aucun vu à ce jour).
- La correction des outils SMT, de `FIFO2_ns.v` (copie en fonction d'état suivant, écrite à la main, du `FIFO2.v` de
  `bsc`, non vérifiée ici) et de la réécriture textuelle du Verilog par cet outil.
- Les sorties combinatoires (valeurs de retour des méthodes) ne sont pas comparées ; seuls l'état et les gardes le sont.
- Les circuits riches en arithmétique (grands multiplieurs, diviseurs) peuvent faire dépasser le délai de Yices ; l'outil
  ne les coupe pas.

## Entrées prises en charge

Un seul module, une seule horloge `CLK`, une remise à zéro synchrone `RST_N`, un état fait de registres intégrés et
d'instances de `FIFO2`, tels que produits par `bsc -verilog`. Tout le reste (autres sous-modules comme des BRAM ou des
RegFile, méthodes d'action toujours actives, plusieurs horloges) est refusé ou non contrôlé.

Les conditions de déclenchement que `bsc` intègre aux effets des règles au lieu de passer par `WILL_FIRE_RL_*` (cas
typique d'une règle dont la seule condition est la garde d'une FIFO) empêchent la coupe ; le contrôle Q le détecte et
l'outil sort avec le code 2. Ajouter à la règle une condition explicite non triviale suffit en général pour que `bsc`
garde le signal.

## Questions fréquentes

**Est-ce que cela remplace la simulation ou la vérification de mon circuit ?**
Non. L'outil ne dit pas si vos règles sont *justes*. Il dit si le Verilog *est* vos règles, telles qu'ordonnancées.

**Pourquoi un seul cycle ?**
Parce que la promesse de `bsc` porte sur un cycle : il se comporte comme une suite de règles. Un cycle depuis un état
quelconque est un petit problème décidable, et il couvre chaque cycle de chaque exécution.

**Pourquoi ne pas faire confiance au compilateur ?**
Vous le pouvez. Cet outil sert quand le compilateur fait partie de votre base de confiance et que vous préférez contrôler
chaque sortie plutôt que de vous fier à son implémentation.

**Puis-je le lancer en CI ?**
Oui. Le [workflow de ce dépôt](.github/workflows/ci.yml) installe `bsc` et l'OSS CAD Suite sur une machine GitHub et lance
la suite de bout en bout.

## Tests

Des tests en Python pur, sur du Verilog et des ordonnancements enregistrés depuis `bsc` 2026.07.1 (`tests/fixtures/`),
couvrent tout ce qui précède le solveur : analyse, réécriture en état suivant, miter et ligne de commande.

```sh
python -m unittest discover -s tests -v
```

La suite de bout en bout compile trois petits modules de `tests/bsv/` (des règles en conflit et une méthode sur des
registres partagés ; une FIFO avec producteur, consommateur et remise à zéro d'un compteur ; un pipeline à deux étages à
gardes implicites). Elle vérifie qu'ils passent, que le déclenchement forcé de chaque règle est refusé, et qu'un module à
condition de déclenchement intégrée est rejeté :

```sh
BSC_HOME=/path/to/bsc TOOLS=/path/to/oss-cad-suite bash tests/run.sh
```

`BSC_HOME` doit contenir `bin/bsc` et `lib/Verilog`. L'intégration continue lance les deux suites, celle de bout en bout
avec les binaires de `bsc` 2026.07.1 et l'OSS CAD Suite.

## Travaux proches

Les auteurs ne connaissent pas d'autre outil qui valide le Verilog de `bsc` contre son ordonnancement. Approches voisines
mais différentes : la traduction de BSV vers PVS par Moore (au niveau du modèle, thèse, université McMaster, 2022), le
calcul Kôika avec son compilateur vérifié (un autre langage), et le contrôle de raffinement de spécifications BSV avec
SPIN (2008).

## Voir aussi

[nextpnr-ecp5-equiv](https://github.com/aizelin/nextpnr-ecp5-equiv) contrôle une étape ultérieure d'un flot matériel : la
netlist écrite par nextpnr-ecp5, face à celle qu'il a reçue.

## Contribuer

Rapports de bogue, cas de test et correctifs sont les bienvenus, en français ou en anglais : voir
[CONTRIBUTING.md](CONTRIBUTING.md) et le [code de conduite](CODE_OF_CONDUCT.md). Les problèmes de sécurité se signalent
en privé, comme indiqué dans [SECURITY.md](SECURITY.md).

## Citation

Pour citer cet outil dans un travail universitaire, utilisez les métadonnées de [CITATION.cff](CITATION.cff).

## Licence

Sous [licence Apache 2.0](LICENSE). Voir [NOTICE](NOTICE).
