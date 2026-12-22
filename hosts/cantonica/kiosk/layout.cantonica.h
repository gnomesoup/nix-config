/* iPhone-style English layout for the Cantonica appliance. */
#define KBD_PIXEL_HEIGHT 300
#define KBD_PIXEL_LANDSCAPE_HEIGHT 300
#define KBD_KEY_BORDER 2

enum layout_id { Letters, Numbers, Symbols, Index, NumLayouts };
static struct key keys_letters[], keys_numbers[], keys_symbols[];
static struct layout layouts[NumLayouts] = {
  [Letters] = {keys_letters, "latin", "letters", true},
  [Numbers] = {keys_numbers, "latin", "numbers", false},
  [Symbols] = {keys_symbols, "latin", "symbols", false},
  /* Upstream reserves the final entry for its internal layout index. */
  [Index] = {keys_letters, "latin", "index", true},
};

static struct key keys_letters[] = {
  {"q", "Q", 1.0, Code, KEY_Q},
  {"w", "W", 1.0, Code, KEY_W},
  {"e", "E", 1.0, Code, KEY_E},
  {"r", "R", 1.0, Code, KEY_R},
  {"t", "T", 1.0, Code, KEY_T},
  {"y", "Y", 1.0, Code, KEY_Y},
  {"u", "U", 1.0, Code, KEY_U},
  {"i", "I", 1.0, Code, KEY_I},
  {"o", "O", 1.0, Code, KEY_O},
  {"p", "P", 1.0, Code, KEY_P},
  {"", "", 0.0, EndRow},

  {"", "", 0.5, Pad},
  {"a", "A", 1.0, Code, KEY_A},
  {"s", "S", 1.0, Code, KEY_S},
  {"d", "D", 1.0, Code, KEY_D},
  {"f", "F", 1.0, Code, KEY_F},
  {"g", "G", 1.0, Code, KEY_G},
  {"h", "H", 1.0, Code, KEY_H},
  {"j", "J", 1.0, Code, KEY_J},
  {"k", "K", 1.0, Code, KEY_K},
  {"l", "L", 1.0, Code, KEY_L},
  {"", "", 0.5, Pad},
  {"", "", 0.0, EndRow},

  {"⇧", "⇧", 1.5, Mod, Shift, .scheme = 1},
  {"z", "Z", 1.0, Code, KEY_Z},
  {"x", "X", 1.0, Code, KEY_X},
  {"c", "C", 1.0, Code, KEY_C},
  {"v", "V", 1.0, Code, KEY_V},
  {"b", "B", 1.0, Code, KEY_B},
  {"n", "N", 1.0, Code, KEY_N},
  {"m", "M", 1.0, Code, KEY_M},
  {"⌫", "⌫", 1.5, Code, KEY_BACKSPACE, .scheme = 1},
  {"", "", 0.0, EndRow},

  {"123", "123", 1.5, Layout, 0, &layouts[Numbers], .scheme = 1},
  {"space", "space", 6.0, Code, KEY_SPACE},
  {"return", "return", 2.5, Code, KEY_ENTER, .scheme = 1},
  {"", "", 0.0, Last},
};

static struct key keys_numbers[] = {
  {"1", "1", 1.0, Code, KEY_1},
  {"2", "2", 1.0, Code, KEY_2},
  {"3", "3", 1.0, Code, KEY_3},
  {"4", "4", 1.0, Code, KEY_4},
  {"5", "5", 1.0, Code, KEY_5},
  {"6", "6", 1.0, Code, KEY_6},
  {"7", "7", 1.0, Code, KEY_7},
  {"8", "8", 1.0, Code, KEY_8},
  {"9", "9", 1.0, Code, KEY_9},
  {"0", "0", 1.0, Code, KEY_0},
  {"", "", 0.0, EndRow},

  {"-", "-", 1.0, Code, KEY_MINUS},
  {"/", "/", 1.0, Code, KEY_SLASH},
  {":", ":", 1.0, Code, KEY_SEMICOLON, .code_mod = Shift, .reset_mod = true},
  {";", ";", 1.0, Code, KEY_SEMICOLON},
  {"(", "(", 1.0, Code, KEY_9, .code_mod = Shift, .reset_mod = true},
  {")", ")", 1.0, Code, KEY_0, .code_mod = Shift, .reset_mod = true},
  {"$", "$", 1.0, Code, KEY_4, .code_mod = Shift, .reset_mod = true},
  {"&", "&", 1.0, Code, KEY_7, .code_mod = Shift, .reset_mod = true},
  {"@", "@", 1.0, Code, KEY_2, .code_mod = Shift, .reset_mod = true},
  {"\"", "\"", 1.0, Code, KEY_APOSTROPHE, .code_mod = Shift, .reset_mod = true},
  {"", "", 0.0, EndRow},

  {"#+=", "#+=", 1.5, Layout, 0, &layouts[Symbols], .scheme = 1},
  {".", ".", 1.4, Code, KEY_DOT},
  {",", ",", 1.4, Code, KEY_COMMA},
  {"?", "?", 1.4, Code, KEY_DOT, .code_mod = Shift, .reset_mod = true},
  {"!", "!", 1.4, Code, KEY_1, .code_mod = Shift, .reset_mod = true},
  {"'", "'", 1.4, Code, KEY_APOSTROPHE},
  {"⌫", "⌫", 1.5, Code, KEY_BACKSPACE, .scheme = 1},
  {"", "", 0.0, EndRow},

  {"ABC", "ABC", 1.5, Layout, 0, &layouts[Letters], .scheme = 1},
  {"space", "space", 6.0, Code, KEY_SPACE},
  {"return", "return", 2.5, Code, KEY_ENTER, .scheme = 1},
  {"", "", 0.0, Last},
};

static struct key keys_symbols[] = {
  {"[", "[", 1.0, Code, KEY_LEFTBRACE},
  {"]", "]", 1.0, Code, KEY_RIGHTBRACE},
  {"{", "{", 1.0, Code, KEY_LEFTBRACE, .code_mod = Shift, .reset_mod = true},
  {"}", "}", 1.0, Code, KEY_RIGHTBRACE, .code_mod = Shift, .reset_mod = true},
  {"#", "#", 1.0, Code, KEY_3, .code_mod = Shift, .reset_mod = true},
  {"%", "%", 1.0, Code, KEY_5, .code_mod = Shift, .reset_mod = true},
  {"^", "^", 1.0, Code, KEY_6, .code_mod = Shift, .reset_mod = true},
  {"*", "*", 1.0, Code, KEY_8, .code_mod = Shift, .reset_mod = true},
  {"+", "+", 1.0, Code, KEY_EQUAL, .code_mod = Shift, .reset_mod = true},
  {"=", "=", 1.0, Code, KEY_EQUAL},
  {"", "", 0.0, EndRow},

  {"_", "_", 1.0, Code, KEY_MINUS, .code_mod = Shift, .reset_mod = true},
  {"\\", "\\", 1.0, Code, KEY_BACKSLASH},
  {"|", "|", 1.0, Code, KEY_BACKSLASH, .code_mod = Shift, .reset_mod = true},
  {"~", "~", 1.0, Code, KEY_GRAVE, .code_mod = Shift, .reset_mod = true},
  {"<", "<", 1.0, Code, KEY_COMMA, .code_mod = AltGr, .reset_mod = true},
  {">", ">", 1.0, Code, KEY_SLASH, .code_mod = Shift, .reset_mod = true},
  {"€", "€", 1.0, Code, KEY_MINUS, .code_mod = AltGr, .reset_mod = true},
  {"£", "£", 1.0, Code, KEY_EQUAL, .code_mod = AltGr, .reset_mod = true},
  {"$", "$", 1.0, Code, KEY_4, .code_mod = Shift, .reset_mod = true},
  {"`", "`", 1.0, Code, KEY_GRAVE},
  {"", "", 0.0, EndRow},

  {"123", "123", 1.5, Layout, 0, &layouts[Numbers], .scheme = 1},
  {".", ".", 1.4, Code, KEY_DOT},
  {",", ",", 1.4, Code, KEY_COMMA},
  {"?", "?", 1.4, Code, KEY_DOT, .code_mod = Shift, .reset_mod = true},
  {"!", "!", 1.4, Code, KEY_1, .code_mod = Shift, .reset_mod = true},
  {"'", "'", 1.4, Code, KEY_APOSTROPHE},
  {"⌫", "⌫", 1.5, Code, KEY_BACKSPACE, .scheme = 1},
  {"", "", 0.0, EndRow},

  {"ABC", "ABC", 1.5, Layout, 0, &layouts[Letters], .scheme = 1},
  {"space", "space", 6.0, Code, KEY_SPACE},
  {"return", "return", 2.5, Code, KEY_ENTER, .scheme = 1},
  {"", "", 0.0, Last},
};
