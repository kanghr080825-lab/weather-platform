(() => {
  const dates = new Set(JSON.parse(document.getElementById("analog-available-days").textContent));
  const months = [...new Set([...dates].map(day => day.slice(0, 7)))];
  const date = document.getElementById("analog-date");
  const time = document.getElementById("analog-time");
  const picker = document.getElementById("analog-date-picker");
  const calendar = document.getElementById("analog-calendar");
  const grid = document.getElementById("analog-calendar-grid");
  const month = document.getElementById("analog-month");
  const steps = [...calendar.querySelectorAll("[data-month-step]")];

  for (const value of months) {
    const [year, number] = value.split("-");
    month.add(new Option(`${year}년 ${Number(number)}월`, value));
  }

  function render() {
    const [year, number] = month.value.split("-").map(Number);
    const first = new Date(Date.UTC(year, number - 1, 1)).getUTCDay();
    const length = new Date(Date.UTC(year, number, 0)).getUTCDate();
    grid.replaceChildren();
    for (const label of ["일", "월", "화", "수", "목", "금", "토"]) {
      const heading = document.createElement("span");
      heading.textContent = label;
      grid.append(heading);
    }
    for (let gap = 0; gap < first; gap++) grid.append(document.createElement("span"));
    for (let day = 1; day <= length; day++) {
      const value = `${month.value}-${String(day).padStart(2, "0")}`;
      const button = document.createElement("button");
      button.type = "button";
      button.className = "btn";
      button.textContent = day;
      button.disabled = !dates.has(value);
      button.setAttribute("aria-label", `${value}${button.disabled ? " · 유사일기도 없음" : ""}`);
      if (value === date.value) button.setAttribute("aria-current", "date");
      button.addEventListener("click", () => {
        date.value = value;
        time.disabled = true;
        date.form.requestSubmit();
      });
      grid.append(button);
    }
    for (const step of steps) {
      const target = month.selectedIndex + Number(step.dataset.monthStep);
      step.disabled = target < 0 || target >= months.length;
    }
  }

  for (const step of steps) {
    step.addEventListener("click", () => {
      month.selectedIndex += Number(step.dataset.monthStep);
      render();
    });
  }
  month.addEventListener("change", render);
  picker.addEventListener("click", () => {
    month.value = date.value.slice(0, 7);
    render();
    calendar.showModal();
  });
  document.getElementById("analog-calendar-close").addEventListener("click", () => calendar.close());
  time.addEventListener("change", () => time.form.requestSubmit());
})();
