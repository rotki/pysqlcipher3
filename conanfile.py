from conan import ConanFile


class OpensslRecipe(ConanFile):
    def requirements(self):
        # OpenSSL 3.5 is the current LTS series. The exact recipe revision is
        # pinned in conan.lock; regenerate it with scripts/update_conan_lock.sh.
        self.requires('openssl/3.5.10')
