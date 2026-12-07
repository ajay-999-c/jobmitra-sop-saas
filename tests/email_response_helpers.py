"""Assert the behavior adapter is the only alteration to approved email documents."""


def assert_approved_email_response(response, path):
    assert response.status_code == 200
    html = response.content.decode("utf-8")
    module = '<script type="module" src="/static/ats-v2/standalone-email-copy.mjs"></script>\n'
    assert html.count(module) == 1
    html = html.replace(module, "", 1)
    bridges = [
        "window.JobmitraStandaloneCopyAllowed=()=>true;\n",
        "window.JobmitraStandaloneCopyAllowed=()=>validate();\n",
    ]
    assert sum(html.count(bridge) for bridge in bridges) == 1
    for bridge in bridges:
        html = html.replace(bridge, "", 1)
    assert html.encode("utf-8") == path.read_bytes()
