Reference tests written on Linux (Qt headless browser + a fake llama-server).
They are NOT ready to run on Windows as they are: they use a scratchpad path
(sys.path.insert(0, S + "/v61/TernDeck")) and Linux tools (Xvfb, Qt WebEngine).
Use them as a guide for what to test. Port them to a tests/ folder that runs on
Windows (pytest or plain python), and add new tests for every new feature.
