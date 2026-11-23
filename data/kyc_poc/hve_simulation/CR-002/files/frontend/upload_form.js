// KYC document upload form (keyboard operable).

export const MAX_FILE_SIZE = 10 * 1024 * 1024; // bytes
export const ACCEPTED_TYPES = ".pdf,.jpg,.jpeg,.png";

export function renderUploadForm(root, onSubmit) {
  const form = document.createElement("form");

  const category = document.createElement("select");
  category.name = "category";
  category.required = true;
  for (const [value, label] of [["proof_of_identity", "Proof of Identity"], ["proof_of_address", "Proof of Address"]]) {
    const option = document.createElement("option");
    option.value = value;
    option.textContent = label;
    category.appendChild(option);
  }

  const input = document.createElement("input");
  input.type = "file";
  input.accept = ACCEPTED_TYPES;
  input.tabIndex = 0;

  const submit = document.createElement("button");
  submit.type = "submit";
  submit.textContent = "Upload";

  form.addEventListener("submit", (event) => {
    event.preventDefault();
    const file = input.files[0];
    if (file && file.size > MAX_FILE_SIZE) {
      alert("The file exceeds the maximum size.");
      return;
    }
    onSubmit({ category: category.value, file });
  });

  form.append(category, input, submit);
  root.appendChild(form);
  return form;
}
