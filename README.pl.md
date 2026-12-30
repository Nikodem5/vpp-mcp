# vpp-mcp: Claude + Visual Paradigm

🇬🇧 [English version](README.md)

Serwer [MCP](https://modelcontextprotocol.io), dzięki któremu Claude potrafi **czytać i edytować projekty Visual Paradigm (`.vpp`)**: diagram klas (klasy, interfejsy, enumeracje, atrybuty, metody, relacje) i diagramy sekwencji. Nie trzeba przy tym otwierać programu.

Powstał przy przedmiocie *Wzorce projektowe* (AGH), gdzie wszystkie diagramy robi się w Visual Paradigm Community Edition. Przydaje się przy uzupełnianiu diagramu klas, rysowaniu kilkunastu diagramów sekwencji i przy studiach wzorców, czyli zmianach w diagramie klas „przed” i „po”.

> Nieoficjalne narzędzie, niezwiązane z firmą Visual Paradigm. Format plików został odczytany z prawdziwych projektów i przetestowany na **Visual Paradigm Community Edition 18.1 (build 20260914)**. Serwer nigdy nie zmienia twojego pliku. Zawsze zapisuje zmienioną **kopię**, ale i tak trzymaj własną kopię zapasową.

Uwaga: opisy narzędzi i komunikaty błędów zwracane przez serwer są po polsku. Dokumentacja formatu w `docs/` jest po angielsku (polski indeks: [docs/README.pl.md](docs/README.pl.md)). Claude radzi sobie z tym bez problemu i odpowiada w twoim języku.

## Co można z nim zrobić

Przykładowe polecenia dla Claude'a:

- „Pokaż, jakie klasy i relacje są w `C:\...\projekt.vpp`.”
- „Zastosuj wzorzec Singleton do klasy `DyspozytorDostaw` i zapisz jako `projekt-singleton.vpp`.”
- „Dodaj Budowniczego dla `Zamowienie` i zrób diagram ‚fragment po zmianach’.”
- „Zastosuj wzorzec Adapter do `BramkaPlatnosci` i `StaraBramka` i zapisz jako `projekt-adapter.vpp`.”
- „Zrób diagram sekwencji dla przypadku użycia *Złóż zamówienie* na podstawie metod z diagramu klas.”
- „Wyeksportuj klasy `Zamowienie`, `Platnosc` i `BramkaPlatnosci` do PlantUML, potrzebuję fragmentu do studium.”

| Narzędzie | Co robi |
|---|---|
| `vpp_project_info` | Podsumowanie projektu: diagramy, liczba klas, aktorzy, przypadki użycia, czy plik jest otwarty w VP. |
| `vpp_list_classes`, `vpp_get_class` | Klasy z atrybutami i metodami w notacji UML, relacje danej klasy, położenie na diagramie. |
| `vpp_list_relationships` | Generalizacje, realizacje, zależności i asocjacje z licznościami i rolami. |
| `vpp_compare` | Porównuje modele klas dwóch plików `.vpp`: dodane, usunięte, przemianowane i zmienione klasy (rodzaj, stereotypy, atrybuty, metody, wartości enumeracji) oraz dodane i usunięte relacje. Pomija układ, diagramy i diagramy sekwencji. |
| `vpp_compare_sequence_diagrams` | Porównuje diagramy sekwencji dwóch plików `.vpp` (wszystkie albo jeden przez `diagram`): dodane, usunięte i przemianowane diagramy, zmienionych uczestników i różnice w przebiegu linia po linii (komunikaty, fragmenty z warunkami, `ref`). Pomija układ, foldery i model klas. |
| `vpp_get_sequence_diagram` | Uczestnicy, komunikaty z numerami jak w VP (1, 1.1, …), fragmenty loop/alt/opt z warunkami. |
| `vpp_export_plantuml` | Fragment diagramu klas jako PlantUML. |
| `vpp_edit_class_model` | Partia zmian w diagramie klas: nowe klasy, interfejsy, enumeracje i klasy abstrakcyjne (z kształtem na diagramie), atrybuty i metody (także `static`, `abstract`, `List<...>`), zmiana i usuwanie składowych, wartości enumeracji, **stereotypy** (`set_stereotype`, np. «Singleton»), relacje każdego rodzaju, usuwanie relacji, przesuwanie, dopasowanie rozmiaru i **automatyczny układ klas** (`auto_layout`: klasy nie nakładają się, linie nie przechodzą przez inne klasy ani się nie krzyżują; można przesunąć tylko wskazane klasy) i **ortogonalne prowadzenie linii** (`auto_route`, domyślnie wywoływane po `auto_layout`: łamane ze zgięciami, rozsunięte wyloty, etykiety krotności i ról obok końców), **nowe diagramy klas** (`add_class_diagram`, opcjonalnie w folderze Model przez `folder`) i **dorysowanie istniejących klas z relacjami na wybranym diagramie** (`add_to_diagram`). Nieznane pola i operacje kończą się błędem, a nie są po cichu pomijane. |
| `vpp_list_patterns`, `vpp_apply_pattern` | **Wzorce kreacyjne i strukturalne:** Singleton, Budowniczy (Builder), Metoda wytwórcza, Fabryka abstrakcyjna, Prototyp; Adapter, Fasada, Dekorator, Kompozyt. Wzorzec jest nakładany na istniejące klasy: dodaje role (klasy, interfejsy, stereotypy), składowe i relacje, a opcjonalnie rysuje diagram „fragment po zmianach”. Wynik to opis ról we wzorcu i lista zmian. |
| `vpp_add_sequence_diagrams` | Całe diagramy sekwencji z opisu: aktorzy, obiekty (także tworzone w trakcie i wywołania statyczne), call, self, create, return, found, sygnał, fragmenty loop/opt/alt, `ref`. Komunikaty są przypięte do metod z diagramu klas. Opcjonalne `folder` przy diagramie umieszcza go w folderze (Model) w Model Explorer (brakujący powstaje; `Rodzic/Dziecko` dla zagnieżdżonego). |
| `vpp_delete_sequence_diagram` | Usuwa diagram sekwencji, np. żeby wygenerować go od nowa. |
| `vpp_render_diagram` | **Podgląd diagramu klas jako PNG** z geometrii zapisanej w pliku (klasy ze składowymi, stereotypy, linie, romby, liczności, role). To nie jest renderer VP, ale pokazuje te same pozycje, więc pozwala ocenić układ bez otwierania programu. Wymaga Pillow (instaluje się razem z serwerem). |
| `vpp_render_sequence` | Podgląd diagramu sekwencji jako PNG (linie życia, aktywacje, komunikaty z numeracją, fragmenty loop/alt/opt, ref). |
| `vpp_verify` | Kontrola struktury pliku. |

## Jak to działa

Plik `.vpp` to baza SQLite. Visual Paradigm zapisuje każdy element modelu i diagramu jako jeden wiersz, którego kolumna `DEFINITION` zawiera element w notacji tekstowej VP. Nie ma publicznej specyfikacji, więc format został odczytany z prawdziwych projektów (m.in. plików zapisanych przez VP Community Edition 18.1 i publicznych projektów `.vpp` z GitHuba) i opisany w [docs/](docs/README.pl.md).

- **Parser i serializator notacji** (`notation.py`): zamienia definicję na drzewo i z powrotem. Odtwarza bajt w bajt każdą definicję zapisaną przez VP (`dump(parse(s)) == s`), więc edycja zmienia tylko to, co naprawdę trzeba. `roundtrip_ok` sprawdza to dla każdej definicji (test dymny sprawdza każdy wiersz twojego projektu).
- **Bezpieczny proces zapisu.** Źródło nigdy nie jest zmieniane. Serwer kopiuje je do pliku tymczasowego obok `output_path`, wykonuje po kolei operacje, a wynik przenosi na miejsce tylko wtedy, gdy wszystkie operacje się udały i weryfikator struktury nie zgłosił błędu. Odmówi też zapisu do pliku, który jest otwarty w VP (obok niego leży plik blokady `.<nazwa>.vpp.lck`).
- **Weryfikator struktury** (`verify.py`): sprawdzenie integralności SQLite, parsowanie i kanoniczna postać każdej definicji, unikalność ID, rozwiązywanie wszystkich odwołań, spójność powiązań model–widok oraz listy elementów głównych i diagramów w `PROJECT_INFO`. To niezmienniki, które spełnia każdy plik zapisany przez VP, więc ich naruszenie oznacza, że edycja coś zepsuła.
- **Automatyczny układ** (`layout.py`): VP rysuje relację jako prostą linię między środkami dwóch kształtów, więc układ jest oceniany dokładnie na tej podstawie. Symulowane wyżarzanie z ustalonym ziarnem (kilka prób, pozycje przyciągane do siatki 10 px) minimalizuje koszt złożony z nakładających się pudełek, linii przechodzących przez inne klasy, przecięć linii, odległości między powiązanymi klasami oraz ogólnego rozmiaru i proporcji obrazu. Podzbiór klas można oznaczyć jako ruchomy, żeby nowe klasy wpasowały się w istniejący układ.
- **Ortogonalne prowadzenie linii** (`layout.py`): wyszukiwanie A* na siatce 10 px prowadzi każdą relację wokół pudełek klas. Krótsze krawędzie są prowadzone najpierw, zgięcia, przecięcia i nakładanie się na wcześniejsze trasy są karane, punkty zaczepienia są rozsuwane wzdłuż boków pudełek, a końce linii są prostopadłe do krawędzi. Krawędź bez trasy wraca do linii prostej.
- **Wzorce kreacyjne i strukturalne** (`patterns.py`): każdy wzorzec to zestawienie tych samych operacji edycji, które udostępnia `vpp_edit_class_model` (dodanie klasy, składowej, zmiana metody, relacja, stereotyp, dopasowanie rozmiaru, diagram fragmentu), więc przechodzi przez ten sam weryfikowany proces.
- **Podglądy PNG** (`render.py`, `render_seq.py`): diagramy klas i sekwencji rysowane biblioteką Pillow z geometrii zapisanej w pliku.

```mermaid
flowchart LR
    A["Żądanie"] --> B["Kopia tymczasowa źródła"]
    B --> C["Wykonaj operacje po kolei"]
    C -->|błąd| X["Usuń plik tymczasowy, oryginał nietknięty"]
    C --> D{"Czy weryfikator przechodzi?"}
    D -->|nie| X
    D -->|tak| E["Przenieś do output_path"]
```

## Bezpieczeństwo

- Każda zmiana trafia do nowego pliku (`output_path`). Oryginał zostaje nietknięty.
- Zmiany są wykonywane na pliku tymczasowym. Wynik powstaje tylko wtedy, gdy **wszystkie** zmiany się udały i weryfikator nie znalazł błędu.
- Serwer nie zapisze do pliku, który jest otwarty w VP. VP trzyma wtedy obok plik `.<nazwa>.vpp.lck`.
- Nie da się usunąć metody, którą wywołuje komunikat na diagramie sekwencji.
- **Po każdej zmianie otwórz plik w VP i od razu go zapisz (Ctrl+S).** VP przepisze go wtedy po swojemu.

## Instalacja

Potrzebujesz:
- Pythona 3.10 lub nowszego i gita (instrukcje dla każdego systemu niżej),
- aplikacji Claude na komputer (Claude Desktop) albo Claude Code.

Instalacja pakietu tworzy też polecenie `vpp-mcp`, skrót do `python -m vpp_mcp`. Jeśli jest w `PATH`, możesz użyć go zamiast `python -m vpp_mcp` w konfiguracji klienta poniżej.

### Windows

**1. Python i git**

Pobierz Pythona z [python.org](https://www.python.org/downloads/) i w instalatorze zaznacz „Add python.exe to PATH”. Sprawdzisz to poleceniem `py --version` albo `python --version`.

Git jest potrzebny, bo serwer instaluje się prosto z repozytorium. Zainstaluj [Git for Windows](https://git-scm.com/download/win) albo poleceniem `winget install Git.Git`.

**2. Zainstaluj serwer**

```
python -m pip install git+https://github.com/Nikodem5/vpp-mcp
```

Sprawdzenie: `python -c "import vpp_mcp.server"` nie powinno wypisać żadnego błędu.

**3a. Dodaj do Claude Desktop**

W aplikacji Claude otwórz **Settings → Developer → Edit Config**. Otworzy się plik `claude_desktop_config.json` (na Windows w `%APPDATA%\Claude\`). Dopisz serwer w sekcji `mcpServers`:

```json
{
  "mcpServers": {
    "visual-paradigm": {
      "command": "python",
      "args": ["-m", "vpp_mcp"]
    }
  }
}
```

Jeśli masz już inne serwery, dopisz sam wpis `"visual-paradigm": {...}` obok nich i pilnuj przecinków. Potem **zamknij i uruchom ponownie aplikację Claude**. Serwer pojawi się na liście narzędzi.

Jeśli Claude nie widzi serwera, zamiast `"python"` wpisz pełną ścieżkę do Pythona, np. `"C:\\Users\\TWOJA_NAZWA\\AppData\\Local\\Programs\\Python\\Python312\\python.exe"`. Ścieżkę pokaże polecenie `where python`.

**3b. Albo dodaj do Claude Code**

```
claude mcp add visual-paradigm -- python -m vpp_mcp
```

### macOS

Najprościej zainstalować serwer w osobnym wirtualnym środowisku. Python z Homebrew blokuje `pip install` poza takim środowiskiem (błąd `externally-managed-environment`).

**1. Python 3.10+ i git**

Przez [Homebrew](https://brew.sh):

```bash
brew install python git
```

Wersję sprawdzisz poleceniem `python3 --version`.

**2. Pobierz i zainstaluj serwer**

```bash
python3 -m venv ~/.vpp-mcp-venv
~/.vpp-mcp-venv/bin/python -m pip install git+https://github.com/Nikodem5/vpp-mcp
```

Sprawdzenie, które nie powinno wypisać błędu:

```bash
~/.vpp-mcp-venv/bin/python -c "import vpp_mcp.server"
```

**3a. Claude Code**

```bash
claude mcp add visual-paradigm -- ~/.vpp-mcp-venv/bin/python -m vpp_mcp
```

**3b. Claude Desktop**

Otwórz **Settings → Developer → Edit Config**. Plik to `~/Library/Application Support/Claude/claude_desktop_config.json`. Wpisz pełną ścieżkę do Pythona z środowiska (`~` nie jest tu rozwijane), czyli `/Users/TWOJA_NAZWA/.vpp-mcp-venv/bin/python`:

```json
{
  "mcpServers": {
    "visual-paradigm": {
      "command": "/Users/TWOJA_NAZWA/.vpp-mcp-venv/bin/python",
      "args": ["-m", "vpp_mcp"]
    }
  }
}
```

Potem całkowicie zamknij (Cmd+Q) i uruchom ponownie Claude Desktop.

### Linux

Najprościej zainstalować serwer w osobnym wirtualnym środowisku. Systemowy Python (Debian/Ubuntu) blokuje `pip install` poza takim środowiskiem (błąd `externally-managed-environment`).

Claude Desktop nie ma oficjalnej wersji na Linuksa, więc na Linuksie używasz Claude Code.

**1. Python 3.10+ i git**

```bash
# Debian/Ubuntu
sudo apt install python3 python3-venv python3-pip git

# Fedora
sudo dnf install python3 git
```

Wersję sprawdzisz poleceniem `python3 --version`.

**2. Pobierz i zainstaluj serwer**

```bash
python3 -m venv ~/.vpp-mcp-venv
~/.vpp-mcp-venv/bin/python -m pip install git+https://github.com/Nikodem5/vpp-mcp
```

Sprawdzenie, które nie powinno wypisać błędu:

```bash
~/.vpp-mcp-venv/bin/python -c "import vpp_mcp.server"
```

**3. Dodaj do Claude Code**

```bash
claude mcp add visual-paradigm -- ~/.vpp-mcp-venv/bin/python -m vpp_mcp
```

Ścieżki do plików `.vpp` podajesz w formacie systemowym, np. `C:\projekty\projekt.vpp`, `/home/ania/projekty/projekt.vpp` albo `/Users/ania/projekty/projekt.vpp`.

### Aktualizacja

Windows:

```
python -m pip install --upgrade --force-reinstall git+https://github.com/Nikodem5/vpp-mcp
```

Linux i macOS:

```bash
~/.vpp-mcp-venv/bin/python -m pip install --upgrade --force-reinstall git+https://github.com/Nikodem5/vpp-mcp
```

Potem uruchom ponownie aplikację Claude.

## Jak z tym pracować

1. Zapisz projekt w VP i najlepiej go zamknij.
2. Poproś Claude'a o zmianę i podaj pełną ścieżkę do pliku `.vpp`. Claude zapisze wynik pod nową nazwą, np. `projekt-v2.vpp`.
3. Otwórz nowy plik w VP, sprawdź i od razu zapisz (Ctrl+S).
4. Uporządkuj linie relacji i ewentualnie podpisy komunikatów. Po `auto_layout` linie są prowadzone ortogonalnie (chyba że podasz `route=false`); `add_to_diagram` domyślnie (`route=true`) prowadzi ortogonalnie tylko linie utworzone przez tę operację i nie rusza istniejących; linie dodane przez `add_relationship` są proste, od krawędzi do krawędzi, a układ jest przybliżony.

Komunikaty na diagramach sekwencji muszą wskazywać metody, które istnieją w klasie odbiorcy, jej nadklasie albo interfejsie. Dopasowanie idzie po nazwie i liczbie argumentów. Jeśli metody brakuje, Claude dodaje ją najpierw do diagramu klas, co jest zgodne z wymaganiem spójności diagramu klas i diagramów sekwencji.

## Ograniczenia

- Obsługiwana jest widoczność `+` (publiczna) i `-` (prywatna). Kody VP dla `#` i `~` nie zostały potwierdzone.
- Aktorzy na diagramach sekwencji są osobnymi elementami o tych samych nazwach co na diagramie przypadków użycia. Tak samo wygląda to w przykładowych projektach VP.
- Brak edycji diagramów przypadków użycia, czynności i stanów. Serwer je tylko wymienia.
- Projekt z kilkoma diagramami klas: domyślnie edytowany jest główny diagram (jedyny albo ten z największą liczbą klas; przy remisie serwer prosi o nazwę). Inny wskazuje się parametrem `diagram`.
- **Diagram to tylko widok modelu**, więc „przed” i „po” nie mogą współistnieć w jednym pliku. Stan „przed” trzeba zachować jako osobną kopię pliku, a w niej można dorysować fragmenty (`add_class_diagram` + `add_to_diagram`).
- Notatki (komentarze UML) nie są obsługiwane.
- Testowane na projektach zapisanych przez VP Community Edition 18.1. Inne wersje mają ten sam format bazy (`DB_VERSION` 20121026), ale nie były sprawdzane w programie.

## Wzorce projektowe

`vpp_list_patterns` opisuje parametry każdego wzorca. Przykład (Budowniczy):

```json
{"pattern": "builder",
 "params": {"product": "Zamowienie", "builder": "BudowniczyZamowienia",
            "concrete_builder": "BudowniczyZamowieniaKlienta", "director": "KierownikZamowien",
            "steps": ["+dodajPozycjeZKoszyka(koszyk : Koszyk) : void", "+ustawUwagi(uwagi : String) : void"],
            "clients": ["Klient"],
            "fragment_diagram": "Wzorzec Budowniczy: fragment po zmianach",
            "fragment_context": ["Koszyk", "PozycjaZamowienia", "Adres"]}}
```

Wzorce strukturalne mają następujące klucze i aliasy:

| Wzorzec | Klucz / alias | Główne parametry | Role (stereotypy pl / en) |
|---|---|---|---|
| Adapter | `adapter` | `target`, `adaptee` (wymagane); `adapter` (domyślnie `<target>Adapter`), `mode` (`object` domyślnie albo `class`), `client` (nazwa lub lista), `operations` (lista lub mapa; domyślnie: skopiowane metody targetu), `target_kind` (`interface` domyślnie, `abstract class`/`abstract`, `class`), `target_operations`, `adaptee_operations` | `Cel`/`Target`, `Adaptowany`/`Adaptee`, `Adapter`, `Klient`/`Client` |
| Fasada | `facade` / `fasada` | `facade`, `subsystems` (wymagane; nazwa lub lista); `operations`, `relationship` (`dependency` domyślnie albo `association`), `client` (nazwa lub lista) | `Fasada`/`Facade`, `Podsystem`/`Subsystem`, `Klient`/`Client` |
| Dekorator | `decorator` / `dekorator` | `component`, `concrete_components`, `concrete_decorators` (wymagane); `decorator` (domyślnie `<component>Decorator`), `component_kind` (`interface` domyślnie, `abstract class`/`abstract`, `class`), `component_operations` | `Komponent`/`Component`, `Konkretny komponent`/`ConcreteComponent`, `Dekorator`/`Decorator`, `Konkretny dekorator`/`ConcreteDecorator` |
| Kompozyt | `composite` / `kompozyt` | `component`, `leaves` (wymagane; nazwa lub lista); `composite` (domyślnie `<component>Composite`), `component_kind`, `component_operations`, `operations` (domyślnie metody dodawania/usuwania/pobierania dziecka w wybranym języku) | `Komponent`/`Component`, `Liść`/`Leaf`, `Kompozyt`/`Composite` |

- **Adapter** tworzy klasę adaptera (brakujące klasy `target`/`adaptee` też powstają): w trybie `object` (domyślnym) realizuje albo dziedziczy po `target` i ma asocjację 1..1 do `adaptee`; w trybie `class` dodatkowo dziedziczy po `adaptee` (który musi być klasą). `client` dostaje zależność `«use»` do `target`. Bez `operations` adapter kopiuje metody targetu; lista może podawać nazwy metod targetu albo pełne metody UML, a mapa `{"metoda targetu": "nowa metoda"}` zmienia nazwy lub podmienia metody.
- **Fasada** tworzy klasę fasady z `operations` i łączy każdy podsystem zależnością `«use»` (domyślnie) albo asocjacją 1..1 (`relationship: "association"`); brakujące podsystemy powstają, a istniejące dostają stereotyp `Podsystem`. `client` dostaje zależność `«use»` do fasady.
- **Dekorator** tworzy abstrakcyjną klasę dekoratora, która realizuje albo dziedziczy po `component` i ma agregację 1..1 do niego; konkretne komponenty realizują albo dziedziczą po `component`, a konkretne dekoratory dziedziczą po dekoratorze.
- **Kompozyt** tworzy klasę kompozytu, która realizuje albo dziedziczy po `component` z agregacją 1 do 0..* do niego (rola `dzieci`/`children`) oraz operacjami zarządzania dziećmi (domyślnie dodaj/usun/pobierz w wybranym języku albo własne `operations`); liście realizują albo dziedziczą po `component`.

Wszystkie wzorce przyjmują wspólne parametry `diagram`, `positions`, `stereotypes` (domyślnie `true`), `language` (domyślnie `pl` albo `en`), `fragment_diagram`, `fragment_context` i `fragment_folder`. Rozmieszczenie nowych klas można ustawić w `positions` (`{"Klasa": [x, y]}`), a diagramy sekwencji „po zmianach” generuje się przez `vpp_add_sequence_diagrams` z `replace_existing`. Typowy przebieg do studium wzorców: kopia „przed” (z fragmentem diagramu), wzorzec nałożony na drugą kopię, diagramy sekwencji, zrzuty z VP.

## Testowanie

CI uruchamia `python -m pytest -v -rs` na Ubuntu, Windows i macOS z Pythonem 3.10–3.13, po sprawdzeniu niezdefiniowanych nazw przez `python -m flake8 --select=F821,F822,F823 vpp_mcp tests`.

Większość testów działa na małym syntetycznym pliku `.vpp`, generowanym na bieżąco przez `tests/conftest.py`, więc nie potrzebuje pliku projektu i działa wszędzie. Tylko testy oznaczone jako `sample` wymagają prawdziwego projektu zapisanego w VP; są pomijane, dopóki nie wskażesz go przez `VPP_SAMPLE`. Testy oznaczone jako `sample` znajdują się w `tests/test_patterns.py`, `tests/test_render.py`, `tests/test_render_seq.py`, `tests/test_folder.py` i `tests/test_seq_top_ref.py`. Próbka jest tylko czytana, a wyniki trafiają do katalogu tymczasowego pytest.

```
VPP_SAMPLE=projekt.vpp python -m pytest -v -rs
```

Testy próbkowe same wybierają klasy i diagramy z dowolnego prawdziwego projektu i są pomijane, gdy projekt ich nie ma (np. test wzorca stosuje edycję i fragment diagramu).

## Test na własnym projekcie

```
git clone https://github.com/Nikodem5/vpp-mcp
cd vpp-mcp
python -m pip install -e ".[dev]"
python tests/smoke_test.py "C:\ścieżka\do\projektu.vpp"
```

Test tylko czyta twój plik. Sprawdza parser i weryfikator, a potem tworzy w katalogu tymczasowym kopię z dwiema przykładowymi klasami i małym diagramem sekwencji. Ścieżkę do kopii wypisuje na końcu, żebyś mógł ją obejrzeć w VP.

## Budowa

| Plik | Rola |
|---|---|
| `vpp_mcp/notation.py` | Parser i serializer tekstowego formatu, w którym VP zapisuje model. Odtwarza bajt w bajt każdą definicję z plików zapisanych przez VP. |
| `vpp_mcp/project.py` | Odczyt: klasy, składowe, typy, relacje, diagramy. |
| `vpp_mcp/edit.py` | Zapis modelu klas i diagramu klas. |
| `vpp_mcp/layout.py` | Automatyczny układ klas (symulowane wyżarzanie) i ortogonalne prowadzenie linii (A*). |
| `vpp_mcp/patterns.py` | Wzorce kreacyjne i strukturalne (Singleton, Budowniczy, Metoda wytwórcza, Fabryka abstrakcyjna, Prototyp, Adapter, Fasada, Dekorator, Kompozyt) zbudowane na operacjach z `edit.py`. |
| `vpp_mcp/sequence.py` | Diagramy sekwencji: generator, usuwanie, opis. |
| `vpp_mcp/compare.py`, `vpp_mcp/compare_seq.py` | Porównywanie dwóch plików bez zapisu: modele klas i diagramy sekwencji. |
| `vpp_mcp/verify.py` | Weryfikator struktury: odwołania, unikalność ID, powiązania model–widok, listy, kanoniczny zapis. |
| `vpp_mcp/render.py`, `vpp_mcp/render_seq.py` | Podglądy PNG diagramów klas i sekwencji (Pillow). |
| `vpp_mcp/server.py` | Serwer MCP (FastMCP, stdio); pakiet instaluje go też jako polecenie `vpp-mcp`. |
| `docs/` | Opis formatu `.vpp`, na którym opiera się serwer. |

Plik `.vpp` to baza SQLite, w której VP zapisuje elementy modelu i diagramów we własnej notacji tekstowej. Szczegóły są w [docs/](docs/README.pl.md).

## Licencja

MIT, zobacz [LICENSE](LICENSE).
