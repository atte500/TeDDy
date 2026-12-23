from teddy_executor.core.domain.models.project_context import (
    ProjectContext,
    ContextItem,
    ImageAttachment,
)


def test_context_item_creation():
    """
    Verify that the ContextItem DTO can be instantiated correctly.
    """
    item = ContextItem(
        path="src/core.py",
        token_count=1200,
        git_status="M",
        scope="Session",
        selected=True,
        auto_prune_reason="Pruned to fit context budget",
    )

    assert item.path == "src/core.py"
    assert item.token_count == 1200
    assert item.git_status == "M"
    assert item.scope == "Session"
    assert item.selected is True
    assert item.auto_prune_reason == "Pruned to fit context budget"


def test_context_item_defaults():
    """
    Verify default values for ContextItem.
    """
    item = ContextItem(path="p", token_count=1, git_status="", scope="Resources")
    assert item.selected is True
    assert item.auto_prune_reason is None


def test_project_context_expansion():
    """
    Verify the expanded fields in ProjectContext.
    """
    item = ContextItem(path="p", token_count=1, git_status="", scope="Resources")
    project_context = ProjectContext(
        header="H",
        content="C",
        items=[item],
        agent_name="Architect",
        system_prompt_tokens=2500,
        total_window=128000,
    )

    assert project_context.items == [item]
    assert project_context.agent_name == "Architect"
    assert project_context.system_prompt_tokens == 2500
    assert project_context.total_window == 128000


def test_project_context_expansion_defaults():
    """
    Verify defaults for the expanded fields in ProjectContext.
    """
    project_context = ProjectContext(header="H", content="C")
    assert project_context.items == []
    assert project_context.agent_name == "Unknown"
    assert project_context.system_prompt_tokens == 0
    assert project_context.total_window == 0


def test_project_context_creation():
    """
    Verify that the ProjectContext dataclass can be instantiated correctly
    and that its attributes are properly assigned.
    """
    header = "Test Header"
    content = "Test Content"
    project_context = ProjectContext(header=header, content=content)

    assert project_context.header == header
    assert project_context.content == content


def test_project_context_supports_optional_git_status():
    """
    Verify that ProjectContext can be initialized with an optional git_status.
    """
    git_status = " M file.py\n?? new.txt"
    project_context = ProjectContext(header="H", content="C", git_status=git_status)

    assert project_context.git_status == git_status


def test_project_context_git_status_defaults_to_none():
    """
    Verify that git_status defaults to None if not provided.
    """
    project_context = ProjectContext(header="H", content="C")
    assert project_context.git_status is None


def test_project_context_content_tokens_defaults_to_zero():
    """
    Verify that content_tokens defaults to 0 if not provided.
    """
    project_context = ProjectContext(header="H", content="C")
    assert project_context.content_tokens == 0


def test_project_context_content_tokens_can_be_set():
    """
    Verify that content_tokens can be set via the constructor.
    """
    project_context = ProjectContext(header="H", content="C", content_tokens=1500)
    assert project_context.content_tokens == 1500


def test_project_context_defaults_to_an_unknown_model_and_unrecorded_cost():
    """
    Verify the reviewer's model and cost rows start from honest placeholders
    instead of an empty cell or a fabricated zero.
    """
    project_context = ProjectContext(header="H", content="C")

    assert project_context.model_name == "Unknown"
    assert project_context.session_cost is None


def test_project_context_keeps_a_recorded_zero_cost_apart_from_an_unrecorded_one():
    """
    Verify a free provider's recorded 0.0 is representable separately from None.
    """
    project_context = ProjectContext(
        header="H",
        content="C",
        model_name="openrouter/free-model",
        session_cost=0.0,
    )

    assert project_context.model_name == "openrouter/free-model"
    assert project_context.session_cost == 0.0


def test_project_context_attachments_default_to_empty():
    """
    Verify a context without images carries an empty attachment list rather than
    requiring every existing caller to supply one.
    """
    project_context = ProjectContext(header="H", content="C")

    assert project_context.attachments == []


def test_project_context_carries_image_attachments():
    """
    Verify a hydrated attachment survives on the context so generation can read
    structured records instead of re-deriving them from rendered text.
    """
    attachment = ImageAttachment(
        path="artifacts/shop-open.png",
        media_type="image/png",
        width=640,
        height=480,
        byte_size=12000,
        digest="sha256:abc123",
    )

    project_context = ProjectContext(header="H", content="C", attachments=[attachment])

    assert project_context.attachments == [attachment]


def test_image_attachment_carries_the_reference_metadata():
    """
    Verify the value object names everything a payload reference line states:
    path, sniffed media type, dimensions, byte size, and digest.
    """
    attachment = ImageAttachment(
        path="artifacts/shop-open.png",
        media_type="image/png",
        width=640,
        height=480,
        byte_size=12000,
        digest="sha256:abc123",
    )

    assert attachment.path == "artifacts/shop-open.png"
    assert attachment.media_type == "image/png"
    assert attachment.width == 640
    assert attachment.height == 480
    assert attachment.byte_size == 12000
    assert attachment.digest == "sha256:abc123"


def test_project_context_attachment_data_defaults_to_empty():
    """
    Verify a context without URL images carries an empty byte map rather than
    requiring every existing caller to supply one.
    """
    project_context = ProjectContext(header="H", content="C")

    assert project_context.attachment_data == {}


def test_project_context_carries_url_image_bytes_apart_from_local_attachments():
    """
    Verify URL image bytes ride on the context alongside the attachment metadata,
    so request building can read them without re-hitting the cache.
    """
    url = "https://example.com/iu/?file=.jpg"
    attachment = ImageAttachment(
        path=url,
        media_type="image/png",
        width=1,
        height=1,
        byte_size=4,
        digest="sha256:abc123",
    )
    payload = b"\x89PNG\r\n\x1a\n"

    project_context = ProjectContext(
        header="H",
        content="C",
        attachments=[attachment],
        attachment_data={url: payload},
    )

    assert project_context.attachments == [attachment]
    assert project_context.attachment_data == {url: payload}
