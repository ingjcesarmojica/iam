from prompts import build_base_prompt, build_rag_block


def test_base_prompt_incluye_contexto():
    texto = build_base_prompt("Ana", "Cali")
    assert "Ana" in texto
    assert "Cali" in texto


def test_base_prompt_valores_por_defecto():
    texto = build_base_prompt("", "")
    assert "no indicado" in texto
    assert "Colombia" in texto


def test_rag_block_vacio():
    assert build_rag_block([]) == ""
    assert build_rag_block(None) == ""


def test_rag_block_con_fuentes():
    texto = build_rag_block([{"source": "guia.pdf", "text": "Contenido útil"}])
    assert "guia.pdf" in texto
    assert "Contenido útil" in texto
