document.querySelector("[data-select-recipients]")?.addEventListener("click", (event) => {
    const recipients = event.currentTarget.closest("fieldset").querySelectorAll('input[type="checkbox"]')
    for (const recipient of recipients) {
        recipient.checked = true
    }
    recipients[0]?.focus()
})
