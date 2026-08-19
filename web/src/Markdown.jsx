/**
 * 리포트 본문의 마크다운을 최소한으로 렌더링한다.
 *
 * 제목, 목록, 굵은 글씨, 문단만 처리하고 나머지는 원문 그대로 보여준다.
 * HTML 문자열을 만들지 않고 React 엘리먼트로 직접 조립하므로 본문에 태그가
 * 섞여 있어도 그대로 글자로 표시된다.
 */

function renderInline(text) {
  return text.split(/(\*\*[^*]+\*\*)/g).map((part, index) => {
    if (part.startsWith("**") && part.endsWith("**") && part.length > 4) {
      return <strong key={index}>{part.slice(2, -2)}</strong>;
    }
    return part;
  });
}

export default function Markdown({ text }) {
  const blocks = [];
  let bullets = [];

  const flushBullets = () => {
    if (bullets.length > 0) {
      blocks.push(
        <ul key={`ul-${blocks.length}`}>
          {bullets.map((item, index) => (
            <li key={index}>{renderInline(item)}</li>
          ))}
        </ul>,
      );
      bullets = [];
    }
  };

  for (const line of text.split("\n")) {
    const trimmed = line.trim();
    const key = `b-${blocks.length}`;

    if (trimmed === "") {
      flushBullets();
    } else if (trimmed.startsWith("### ")) {
      flushBullets();
      blocks.push(<h3 key={key}>{renderInline(trimmed.slice(4))}</h3>);
    } else if (trimmed.startsWith("## ")) {
      flushBullets();
      blocks.push(<h2 key={key}>{renderInline(trimmed.slice(3))}</h2>);
    } else if (trimmed.startsWith("# ")) {
      flushBullets();
      blocks.push(<h2 key={key}>{renderInline(trimmed.slice(2))}</h2>);
    } else if (trimmed.startsWith("- ") || trimmed.startsWith("* ")) {
      bullets.push(trimmed.slice(2));
    } else {
      flushBullets();
      blocks.push(<p key={key}>{renderInline(trimmed)}</p>);
    }
  }

  flushBullets();
  return <>{blocks}</>;
}
